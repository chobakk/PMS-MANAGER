"""Pack the Navisworks triangle streams into the files the Site Monitor's 3D page reads (any number of units).

    python pack.py <mesh1.bin;mesh2.bin> <catalog.tsv or ''> <out folder> <work folder> [units "52,53,CIVIL_SITE"; empty = all]

Output (all in <out folder>):
    <unit>.bin     every triangle of one unit, quantised to 1 cm (or coarser only for units wider than 650 m)
    model3d.bin    one box per Navisworks primitive (+ one box per tag that has no geometry): the fast overview the page shows before a unit's detail is loaded
    model3d.json   tags (key, name, unit), units, box-model header
Tags: equipment / foundations / structures by their Navisworks name (matched to the database tag names), pipes by line number,
everything else "STR:<unit>:<structure>" - so the whole model is searchable and selectable.
"""
import csv, collections, json, math, os, re, struct, sys
from array import array

HERE = os.path.dirname(os.path.abspath(__file__))
MESH, CATALOG, OUT, TMP = sys.argv[1:5]
UNITS = {u.strip() for u in sys.argv[5].split(',') if u.strip()} if len(sys.argv) > 5 else set()      # empty = every unit
os.makedirs(OUT, exist_ok=True)
os.makedirs(TMP, exist_ok=True)
tagrx = re.compile(r'^/(?:FO-|FOUN-)?([A-Z]{1,4})-(\d{4})([A-Z0-9]{0,3})\.?$')
piperx = re.compile(r'^/[A-Z0-9]{2,5}-(\d{2})-\d{3}-')
mk = lambda s: re.sub(r'[\s\-_/.]+', '', s.upper())

# --- tag logic: database names win (exact, then same equipment number) ------------------------------
DATA = os.environ.get('NAV3D_DATA') or HERE          # tags.json (database tag names by unit) is written there by build_model3d.py
def _opt(name):
    p = os.path.join(DATA, name)
    return json.load(open(p, encoding='utf-8')) if os.path.exists(p) else {}
db = _opt('tags.json')
prs = re.compile(r'^([A-Z]{1,4})-?(\d{4})\s*([A-Z0-9]*)')
exact, stem, dbname = {}, collections.defaultdict(list), {}
for u, tl in db.items():
    for t in tl:
        m = prs.match(t.upper().replace(' ', ''))
        if not m:
            continue
        k = mk(t); dbname[k] = t; exact[(m[1], m[2], m[3])] = k; stem[(m[1], m[2])].append(k)
tp = _opt('tagpos.json')                    # optional display names; without it the Navisworks name is used
tags = []                                   # rebuilt from scratch: indices are private to this run
tidx = {}
def tag_index(k, name, u, pipe_unit=None):
    if k not in tidx:
        tidx[k] = len(tags); d = {'k': k, 't': name, 'u': u}
        if pipe_unit:
            d['p'] = pipe_unit
        tags.append(d)
    return tidx[k]
def classify(name, kind):
    """-> (tag index, unit) or (None, None)"""
    if name.startswith('STR:'):
        _, u, nm = name.split(':', 2)
        return tag_index('STR:' + u + ':' + nm, nm, u), u
    if kind == 3:
        nm = name.lstrip('/'); m = piperx.match(name)
        return tag_index('PIPE:' + nm, nm, '', m[1] if m else None), (m[1] if m else None)
    m = tagrx.match(name)
    if not m:
        return None, None
    key = (m[1], m[2], m[3]); u = key[1][:2]
    dk = exact.get(key) or (stem[(key[0], key[1])][0] if stem.get((key[0], key[1])) else None)
    if dk:
        return tag_index(dk, dbname[dk], u), u
    nm = f'{key[0]}-{key[1]}' + (f' {key[2]}' if key[2] else '')
    k2 = mk(nm)
    return tag_index(k2, tp.get(k2, {}).get('t', nm), u), u

def records():
    for MF in [x for x in MESH.split(';') if x]:
        f = open(MF, 'rb'); size = os.fstat(f.fileno()).st_size
        print('reading', MF, flush=True)
        while f.tell() < size:
            head = f.read(3)
            if len(head) < 3:
                break
            try:
                kind = head[0]; nl = struct.unpack('<H', head[1:3])[0]; name = f.read(nl).decode('utf-8')
                nv, ni = struct.unpack('<ii', f.read(8))
                V = array('f'); V.fromfile(f, nv * 3); I = array('i'); I.fromfile(f, ni)
            except (EOFError, struct.error, UnicodeDecodeError, ValueError):
                print('truncated record - stopping'); break
            yield kind, name, nv, ni, V, I

# --- phase A: where is the plant? (stray objects parked at 0,0 or far away must not stretch the boxes) ---------------
xs, ys, n = [], [], 0
for kind, name, nv, ni, V, I in records():
    n += 1
    if n % 25 == 0 and nv:
        xs.append((min(V[0::3]) + max(V[0::3])) / 2); ys.append((min(V[1::3]) + max(V[1::3])) / 2)
xs.sort(); ys.sort()
pct = lambda a, p: a[min(len(a) - 1, int(len(a) * p))]
WX0, WX1, WY0, WY1 = pct(xs, 0.02) - 500, pct(xs, 0.98) + 500, pct(ys, 0.02) - 500, pct(ys, 0.98) + 500
print('plant window', round(WX0), round(WX1), round(WY0), round(WY1), 'from', n, 'primitives', flush=True)
def in_plant(V):
    if not V:
        return False
    x0, x1, y0, y1, z0, z1 = min(V[0::3]), max(V[0::3]), min(V[1::3]), max(V[1::3]), min(V[2::3]), max(V[2::3])
    return WX0 < x0 and x1 < WX1 and WY0 < y0 and y1 < WY1 and -80 < z0 and z1 < 400 and x1 - x0 < 800 and y1 - y0 < 800

# --- phase B: sort the records into one temp file per unit; boxes + unit bounds on the way ------------------------------
bounds, tmpf, nprim = {}, {}, collections.Counter()
bx, btag, bkind = array('f'), array('I'), array('B')
skipped = 0
for kind, name, nv, ni, V, I in records():
    ti, u = classify(name, kind)
    if ti is None or not u or (UNITS and u not in UNITS) or not in_plant(V):
        skipped += 1; continue
    if u not in tmpf:
        tmpf[u] = open(os.path.join(TMP, f'unit_{u}.rec'), 'wb'); bounds[u] = [1e9, 1e9, 1e9, -1e9, -1e9, -1e9]
    tmpf[u].write(struct.pack('<IBii', ti, kind, nv, ni)); V.tofile(tmpf[u]); I.tofile(tmpf[u])
    B = bounds[u]; b = [min(V[0::3]), min(V[1::3]), min(V[2::3]), max(V[0::3]), max(V[1::3]), max(V[2::3])]
    for k in range(3):
        B[k] = min(B[k], b[k]); B[k + 3] = max(B[k + 3], b[k + 3])
    bx.extend(b); btag.append(ti); bkind.append(kind); nprim[u] += 1
    if sum(nprim.values()) % 100000 == 0:
        print('sorted', sum(nprim.values()), 'primitives', flush=True)
for f in tmpf.values():
    f.close()
print('primitives', sum(nprim.values()), 'skipped', skipped, 'units', sorted(nprim), flush=True)

# --- catalogue: every Navisworks tag name without geometry still becomes a searchable tag with a placeholder box ---------
added = 0
if CATALOG and os.path.exists(CATALOG):
    seen_geom = set(btag)
    for r in csv.reader(open(CATALOG, encoding='utf-8-sig'), delimiter='\t'):
        if len(r) < 10:
            continue
        m = tagrx.match(r[0])
        if not m:
            continue
        kind = 1 if r[0].startswith(('/FO-', '/FOUN-')) or 'FUND' in r[2] or 'FOUN' in r[2] else (0 if 'EQUI' in r[2] else 2)
        ti, u = classify(r[0], kind)
        if ti is None or ti in seen_geom or (UNITS and u not in UNITS):
            continue
        try:
            b = [float(x) for x in r[3:9]]
        except ValueError:
            continue
        if not (WX0 < b[0] and b[3] < WX1 and WY0 < b[1] and b[4] < WY1 and -80 < b[2] and b[5] < 400 and b[3] - b[0] < 800 and b[4] - b[1] < 800) or b[3] < b[0]:
            continue
        seen_geom.add(ti); bx.extend(b); btag.append(ti); bkind.append(kind); added += 1
        if u not in bounds:
            bounds[u] = [1e9, 1e9, 1e9, -1e9, -1e9, -1e9]
        B = bounds[u]
        for k in range(3):
            B[k] = min(B[k], b[k]); B[k + 3] = max(B[k + 3], b[k + 3])
print('catalogue: tags without geometry added', added, flush=True)

# --- only some units: keep just the tags that have a box (the tag list would otherwise hold every unit's names)
remap = None
if UNITS:
    used = sorted(set(btag)); remap = {o: n for n, o in enumerate(used)}
    tags = [tags[i] for i in used]; btag = array('I', [remap[x] for x in btag])
    print('tags kept for the chosen units', len(tags), flush=True)

# --- phase C: one packed file per unit ---------------------------------------------------------------------------------
def pad4(b):
    return b + b'\0' * ((4 - len(b) % 4) % 4)
units_out = []
for u in sorted(nprim):
    B = bounds[u]; o = [B[0] - 2, B[1] - 2, B[2] - 2]
    ext = max(B[3] - B[0], B[4] - B[1], B[5] - B[2]) + 4
    Q = max(0.01, math.ceil(ext / 65000 * 1000) / 1000)
    tag, kind_a, vs, vc, is_, ic = array('I'), array('B'), array('I'), array('I'), array('I'), array('I')
    v, raw = array('H'), array('I'); nv_t = ni_t = 0
    f = open(os.path.join(TMP, f'unit_{u}.rec'), 'rb'); size = os.fstat(f.fileno()).st_size
    while f.tell() < size:
        ti, kind, nv, ni = struct.unpack('<IBii', f.read(13))
        V = array('f'); V.fromfile(f, nv * 3); I = array('i'); I.fromfile(f, ni)
        q = array('H', bytes(nv * 6))
        for j in range(nv * 3):
            val = int(round((V[j] - o[j % 3]) / Q)); q[j] = 0 if val < 0 else (65535 if val > 65535 else val)
        tag.append(remap[ti] if remap else ti); kind_a.append(kind); vs.append(nv_t); vc.append(nv); is_.append(ni_t); ic.append(ni)
        v.extend(q); nv_t += nv; raw.frombytes(I.tobytes()); ni_t += ni
    f.close(); os.remove(os.path.join(TMP, f'unit_{u}.rec'))
    hdr = json.dumps({'unit': u, 'origin': o, 'q': Q, 'nPrim': len(tag), 'nVert': nv_t, 'nIdx': ni_t, 'idx32': True, 'tag32': True}).encode()
    blob = pad4(b'M3D1' + struct.pack('<I', len(hdr)) + hdr)
    blob += pad4(tag.tobytes()) + pad4(kind_a.tobytes())
    for arr in (vs, vc, is_, ic):
        blob += arr.tobytes()
    blob += pad4(v.tobytes()) + pad4(raw.tobytes())
    open(os.path.join(OUT, f'{u}.bin'), 'wb').write(blob)
    units_out.append(u)
    print(u, 'prims', len(tag), 'verts', nv_t, 'tris', ni_t // 3, 'MB', round(len(blob) / 1e6, 1), 'q', Q, flush=True)

# --- the overview box model -----------------------------------------------------------------------------------------------
nb = len(btag)
gmin = [min(bx[k::6]) for k in range(3)]; gmax = [max(bx[3 + k::6]) for k in range(3)]
org = [gmin[k] - 1 for k in range(3)]
QB = max(0.05, math.ceil((max(gmax[k] - gmin[k] for k in range(3)) + 2) / 32000 * 1000) / 1000)
rawb = array('h', [0] * (nb * 6))
for i in range(nb):
    for k in range(6):
        val = int(round((bx[i * 6 + k] - org[k % 3]) / QB)); rawb[i * 6 + k] = -32768 if val < -32768 else (32767 if val > 32767 else val)
blob = rawb.tobytes() + btag.tobytes() + bkind.tobytes()
open(os.path.join(OUT, 'model3d.bin'), 'wb').write(blob)
def unit_key(u):
    return (0, int(u), '') if u.isdigit() else (1, 0, u)
ucount = collections.Counter(t['u'] for t in tags if t['u'])
all_units = sorted(set(units_out) | {u for u, c in ucount.items() if c >= 20 and (not UNITS or u in UNITS)}, key=unit_key)      # units with detail, or at least 20 named tags
json.dump({'fmt': 2, 'n': nb, 'q': QB, 'origin': org, 'units': all_units, 'detail': units_out, 'tags': tags}, open(os.path.join(OUT, 'model3d.json'), 'w'), separators=(',', ':'))
print('boxes', nb, 'MB', round(len(blob) / 1e6, 1), 'tags', len(tags), 'units', all_units)
