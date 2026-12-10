"""Soleh Iran's own daily report  "Daily Report(1405.09.16)-(07-12-2026).xlsb"  ->  the same stg.* rows as our daily PMS,
so it loads as a DailyPMS snapshot (PMS tree, narrative, manpower, machinery) and Site Monitor / Reports show it unchanged.

Sheets used:  'PMS (n)'  the PMS tree: A parent ID, B activity ID, D tag, Q name; plan / actual % by the header labels
              'Narrative'  site activity lines (UNIT-xx lines set the unit)
              'Man Power'  Direct (left) and Indirect (right) lists, Local / Non Local x Day / Night / Rest
              'Machinery'  two coded lists (MCV.., MME..), Day / Night / Idle / Repair
Not read yet: 'PMS EXTRA', 'Material', 'General Information & HSE', 'P6' sheets."""
import os, re
from .parsers import Result, ParseError, num, txt, pct, from_serial
from .xlsb import XlsbWorkbook
from .xlsx import Workbook

ALIAS = 'Soleh Iran'      # dim.ContractorAlias -> SOI


def is_soleh_daily(name):
    n = name.lower()
    return n.startswith('daily report') and n.endswith(('.xlsb', '.xlsx', '.xlsm'))


class _Book:      # one reader for .xlsb and .xlsx
    def __init__(self, path):
        self.wb = XlsbWorkbook(path) if path.lower().endswith('.xlsb') else Workbook(path)
        self.names = self.wb.sheet_names() if hasattr(self.wb, 'sheet_names') else list(self.wb.sheets)

    def sheet(self, test):
        return next((s for s in self.names if test(s.strip())), None)

    def rows(self, sheet, max_col=45, max_row=6000):
        return self.wb.rows(sheet, max_col=max_col, max_row=max_row)


def parse(path, name=None):
    b = _Book(path)
    res = Result('DailyPMS')
    res.report_no = res.root_plan = res.root_act = None
    pms = live_pms(b, name or path, res)
    _pms(b, pms, res)
    res.pms_sheet, res.soleh = pms, None
    try:      # their own tables (soleh.*): a failure here must not stop the day's PMS
        from . import soleh_tables
        res.soleh = soleh_tables.read(b, pms)
        _site_monitor(res)
    except Exception as e:
        res.check('Soleh tables read', 'ok', str(e)[:200], False, warn_only=True)
    no = re.findall(r'\d+', res.report_no or '')      # 'SI-DR-CV-456' -> '456' (the column holds the number, as in our files)
    res.stg['SiteDaily'] = [{'ReportNo': no[-1] if no else None, 'Weather': None, 'TempText1': None, 'TempText2': None, 'ManHoursCum': None,
                             'DirectToday': None, 'IndirectToday': None, 'ProjectPlanCum': res.root_plan, 'ProjectActualCum': res.root_act}]
    for part, sheet in ((_narrative, b.sheet(lambda s: s.lower() == 'narrative')), (_manpower, b.sheet(lambda s: s == 'Man Power')),
                        (_machinery, b.sheet(lambda s: s == 'Machinery'))):
        if not sheet:
            res.notes.append(f'{part.__name__[1:]}: sheet not found')
            continue
        try:
            part(b, sheet, res)
        except Exception as e:      # one bad sheet must not stop the day
            res.check(f'{sheet.strip()} sheet read', 'ok', str(e)[:200], False, warn_only=True)
    sd = res.stg['SiteDaily'][0]
    sd['DirectToday'] = sum(m['Headcount'] for m in res.stg['Manpower'] if m['DirectIndirect'] == 'Direct' and m['Shift'] in 'DN') or None
    sd['IndirectToday'] = sum(m['Headcount'] for m in res.stg['Manpower'] if m['DirectIndirect'] == 'Indirect' and m['Shift'] in 'DN') or None
    return res


def _site_monitor(res):
    """Site Monitor pages from their own PMS: quantities per tag (fact.TagQuantity: one 'sheet' per work item, Estimate / Done / Remain)
    and the plan curve where their sheet holds cumulative % per day (older layouts; newer files hold quantities there)"""
    from .parsers import compact_curve
    for p in res.soleh['Progress']:
        est = p['QtyNew'] or p['QtyContract']
        if p['Source'] != 'PMS' or not p['Tag'] or not est:
            continue
        base = {'SourceSheet': (p['ActivityName'] or 'PMS')[:30], 'RowNo': p['RowNo'], 'Phase': None, 'UnitCode': None, 'Category': p['UOM'],
                'Tag': p['Tag'], 'Item': p['ActivityName'], 'SubContractor': ALIAS, 'Priority': None, 'Side': None, 'Maker': None, 'Remark': p['ActivityID']}
        done = p['QtyNow'] or 0
        for m, v in (('Estimate', est), ('Done', done), ('Remain', max(est - done, 0))):
            res.stg['TagQuantity'].append(dict(base, Measure=m, Value=v))
    by = {}
    for c in res.soleh['PlanCurve']:
        if c['Source'] == 'PMS':
            by.setdefault(c['ActivityID'], []).append((int(c['CurveDate'].strftime('%Y%m%d')), c['Value']))
    curve = [(a, dk, v) for a, pts in by.items() if max(v for _, v in pts) <= 1.0001 for dk, v in pts]
    root = next((a['ActivityID'] for a in res.stg['Activity'] if not a['ParentActivityID']), None)
    if curve and max((v for _, v in by.get(root, [])), default=0) > 0.5:      # a whole plan only (newer files: a few rows) - else the last one stays
        compact, hashes, res.curve_sha1 = compact_curve(curve)
        res.stg['Curve'] = [{'ActivityID': a, 'DateKey': dk, 'PlanCum': v} for a, dk, v in compact]
        res.stg['CurveAct'] = hashes
        res.notes.append(f'plan curve: {len(by)} activities, {len(compact)} change points')
    res.notes.append(f"tag quantities: {len(res.stg['TagQuantity']) // 3} items with a tag")


def live_pms(b, name, res):
    """their files hold many copies: 'PMS' (sometimes a stub), 'PMS (2)' ... 'PMS (9)'. The live one = the highest number whose
    header reads and whose date is the report's date (from the file name); else the highest number that reads."""
    from .parsers import date_from_name
    no = lambda s: int((re.findall(r'\d+', s) or ['-1'])[0])
    cands = sorted((s for s in b.names if re.fullmatch(r'PMS\s*(\(\d+\))?', s.strip(), re.I)), key=no, reverse=True)
    want, first, why = date_from_name(os.path.basename(name)), None, []
    for s in cands:
        try:
            t = Result('DailyPMS'); t.report_no = None
            _pms(b, s, t)
        except Exception as e:
            why.append(f'{s.strip()}: {e}'); continue
        if t.data_date == want or want is None:
            first = s; break
        first = first or s
    if not first:
        raise ParseError('no readable "PMS (n)" sheet: ' + ('; '.join(why)[:300] or 'not a Soleh Iran daily report'))
    if len(cands) > 1:
        res.notes.append(f'PMS sheet used: {first.strip()} (of {len(cands)} copies)')
    return first


def _pms(b, sheet, res):
    from .soleh_tables import id_cols, parent_of
    head, cols, acts, hr, data = {}, None, [], None, []
    for r, cells in b.rows(sheet):
        if cols is None:
            head[r] = cells
            if any(txt(v) == 'Activities' for v in cells.values()):
                hr = r
            if hr and any(txt(v) == 'Plan%' for v in cells.values()):
                cols = _pms_cols(head, hr, r)
                for rr in range(1, hr):      # "Report NO:  SI-DR-CV-  456 ...  Date :  46363"
                    row = head.get(rr, {})
                    for c, v in row.items():
                        t = (txt(v) or '').lower()
                        if t.startswith('date'):
                            d = next((from_serial(row[k]) for k in sorted(row) if k > c and from_serial(row[k])), None)
                            res.data_date = res.date_in_file = d or res.data_date
                        if t.startswith('report no'):
                            res.report_no = ''.join(txt(row[k]) or '' for k in sorted(row) if c < k < c + 4 and not (txt(row[k]) or '').lower().startswith('date'))[:40]
            continue
        data.append((r, cells))
    pc, ic = id_cols(data)      # the ID / parent ID columns move between their layouts
    ids = {txt(c.get(ic)) for _, c in data}
    tagc = next((c for c, v in head.get(hr, {}).items() if (txt(v) or '').lower() == 'tag'), None)
    for r, cells in data:
        aid = txt(cells.get(ic))
        if not aid or aid.strip().lower() == 'x':      # 'x' = a stray row in their sheet
            continue
        parent = txt(cells.get(pc)) if pc else parent_of(aid, ids)
        g = lambda k: cells.get(cols[k]) if cols.get(k) else None
        acts.append({'ActivityID': aid[:60], 'ParentActivityID': (parent or '')[:60] or None, 'LVL': None, 'RowNo': r,
                     'ActivityName': (txt(g('Name')) or aid)[:300], 'UnitCode': None, 'Discipline': None, 'TagOwn': (txt(cells.get(tagc)) or '')[:80] or None,
                     'SubContractorText': None, 'SubContractorActivityID': None,
                     'PlanStart': from_serial(g('PStart')), 'PlanFinish': from_serial(g('PFinish')), 'PlanDuration': None,
                     'WV': num(g('WV')), 'WF': num(g('WF')),
                     'PlanLast': pct(g('PlanLast')), 'ActualLast': pct(g('ActLast')), 'PlanToday': pct(g('PlanToday')),
                     'ActualToday': pct(g('ActToday')), 'PlanCum': pct(g('PlanCum')), 'ActualCum': pct(g('ActCum')),
                     'ActualStart': None, 'ActualFinish': None})
    if cols is None:
        raise ParseError(f'{sheet}: header rows ("Activities" / "Plan%") not found')
    if res.data_date is None:
        raise ParseError(f'{sheet}: report date ("Date :") not found above the header')
    seen, keep = set(), []
    for a in acts:      # an ID on two rows: keep the first
        if a['ActivityID'].lower() not in seen:
            seen.add(a['ActivityID'].lower()); keep.append(a)
    by = {a['ActivityID']: a for a in keep}
    loops = []
    for a in keep:      # a parent chain that comes back to itself would hang the tree: cut it there
        seen_ids, p = {a['ActivityID']}, a
        while p['ParentActivityID'] in by:
            if p['ParentActivityID'] in seen_ids:
                loops.append(p['ActivityID']); p['ParentActivityID'] = None; break
            p = by[p['ParentActivityID']]; seen_ids.add(p['ActivityID'])
    if loops:
        res.check('PMS parent IDs without loops', 0, len(loops), False, warn_only=True, detail='parent removed at: ' + ', '.join(loops)[:300])
    for a in keep:      # level, unit (3rd code part, e.g. SI1.CI.45) and discipline (name of the ancestor coded like SI1.CI.45.CV)
        chain, p = [a], a
        while p['ParentActivityID'] in by:
            p = by[p['ParentActivityID']]; chain.append(p)
        a['LVL'] = len(chain)
        parts = a['ActivityID'].split('.')
        if len(parts) >= 3 and re.fullmatch(r'\d{2,3}', parts[2]):
            a['UnitCode'] = parts[2]
        four = next((x for x in chain if len(x['ActivityID'].split('.')) == 4 and re.fullmatch(r'[A-Z]{2,4}', x['ActivityID'].split('.')[3])), None)
        a['Discipline'] = four['ActivityName'][:80] if four else None
        if a['ParentActivityID'] not in by:
            a['ParentActivityID'] = None
    res.stg['Activity'] = keep
    root = next((a for a in keep if a['ParentActivityID'] is None), None)
    res.root_plan, res.root_act = (root['PlanCum'], root['ActualCum']) if root else (None, None)
    res.notes.append(f'{sheet.strip()}: {len(keep)} activities, project {res.root_act} actual / {res.root_plan} plan')


def _pms_cols(head, gr, sr):
    """columns by the two header rows: group row (forward-filled) + sub row"""
    g, s = head.get(gr, {}), head.get(sr, {})
    out, group = {}, None
    for c in range(1, max(list(g) + list(s)) + 1):
        group = txt(g.get(c)) or group
        sub = txt(s.get(c)) or ''
        key = (group or '', sub)
        if txt(g.get(c)) == 'Activities': out['Name'] = c
        elif txt(g.get(c)) == 'W.F': out['WF'] = c
        elif txt(g.get(c)) == 'W.V': out['WV'] = c
        elif sub.lower() == 'plan start': out['PStart'] = c
        elif sub.lower() == 'plan finish': out['PFinish'] = c
        for grp, k in (('Up to Last', 'Last'), ('Today', 'Today'), ('Up to Now', 'Cum')):
            if key[0] == grp and sub == 'Plan%': out['Plan' + k] = c
            if key[0] == grp and sub == 'Actual%': out['Act' + k] = c
    need = ('Name', 'WF', 'WV', 'PlanCum', 'ActCum')
    miss = [k for k in need if k not in out]
    if miss:
        raise ParseError('PMS sheet: columns not found: ' + ', '.join(miss))
    return out


def _narrative(b, sheet, res):
    started, unit, line = False, None, 0
    for r, cells in b.rows(sheet, max_col=30):
        texts = [v.strip() for c, v in sorted(cells.items()) if isinstance(v, str) and v.strip()]
        if not texts:
            continue
        if not started:
            started = any(t.lower().startswith('site activities') for t in texts)
            continue
        for t in texts:
            u = re.fullmatch(r'UNIT\s*-?\s*(\d{2,3})', t, re.I)
            if u:
                unit = u.group(1); continue
            if len(t) < 12 and t.isascii():      # 'civil', 'piping' ... sub-headings
                continue
            line += 1
            res.stg['Narrative'].append({'Section': 'Site Activities', 'LineNum': line, 'RowNo': r, 'Text': t[:1000], 'UnitCode': unit, 'Tag': None})
    res.notes.append(f"narrative {len(res.stg['Narrative'])} lines")


def _manpower(b, sheet, res):
    # left: A group, B trade, C-E Local D/N/R, F-H Non Local D/N/R  (Direct) | right: K group, L trade, M-O, P-R (Indirect)
    blocks = (('Direct', 'SID', 1, 2, 3), ('Indirect', 'SII', 11, 12, 13))
    group, order = {}, {}
    for r, cells in b.rows(sheet, max_col=25, max_row=400):
        if r < 5:
            continue
        for di, pre, gc, nc, vc in blocks:
            gname, tname = txt(cells.get(gc)), txt(cells.get(nc))
            if gname and not tname:
                group[di] = gname; continue
            if not tname or 'total' in tname.lower():
                continue
            order[di] = order.get(di, 0) + 1
            code = f'{pre}.{order[di]:03d}'      # their sheet has no trade codes: the row order is the code
            for k in range(6):
                v = num(cells.get(vc + k))
                if v:
                    res.stg['Manpower'].append({'ContractorAlias': ALIAS, 'TradeCode': code, 'GroupCode': pre, 'GroupName': (group.get(di) or di)[:80],
                                                'TradeName': tname[:120], 'DirectIndirect': di, 'SortOrder': order[di] + (0 if di == 'Direct' else 500),
                                                'IsLocal': 1 if k < 3 else 0, 'Shift': 'DNR'[k % 3], 'Headcount': v})
    res.notes.append(f"manpower {len(res.stg['Manpower'])} cells")


def _machinery(b, sheet, res):
    # two coded lists: A code, B class, C disc, D name, E-H Day/Night/Idle/Repair | J code, K class, L disc, M name, N-Q
    order = 0
    for r, cells in b.rows(sheet, max_col=25, max_row=400):
        for cc in (1, 10):
            code = txt(cells.get(cc))
            if not code or not re.fullmatch(r'M[A-Z]{1,4}\d{2,4}', code):
                continue
            order += 1
            for k in range(4):
                v = num(cells.get(cc + 4 + k))
                if v:
                    res.stg['Machinery'].append({'ContractorAlias': ALIAS, 'MachineCode': code, 'Class': (txt(cells.get(cc + 1)) or '')[:40] or None,
                                                 'Discipline': (txt(cells.get(cc + 2)) or '')[:40] or None, 'MachineName': (txt(cells.get(cc + 3)) or code)[:120],
                                                 'SortOrder': order, 'Status': 'DNIR'[k], 'Qty': v})
    res.notes.append(f"machinery {len(res.stg['Machinery'])} cells")
