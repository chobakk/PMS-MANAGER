"""
Cost workbook "AC - Monthly.xlsx" (22-BI\\...\\Data) -> schema cost (sql\\06_cost.sql).

Sheets read (found by name; columns found by header text where the sheet has headers):
    CBS.            cost packages: code, name, weight, BAC, actual to date, EV, CV, CPI
    AC-Monthly      actual cost per package per Jalali month (row 1 = year, row 2 = month name)
    EV              A-E: progress % and EV by date;  T-Z: monthly actual %, income CNY/IRR, CNY rate
    واحد مالی       finance unit cost titles per month (IRR)
    امورقراردادها   contractor invoices (contractor, contract no, invoice, discipline, unit, cost, month)
    درآمد خالص      progress statements and liquidity received
Not read: Contract (a printed invoice form), Sheet4 (a pivot of امورقراردادها).
The whole file loads in one transaction; a reload of the same month replaces that snapshot.
"""
import datetime as dt
import os
import re

from .xlsx import Workbook
from .parsers import num, txt, from_serial, jalali_to_gregorian, date_key, ParseError
from . import db

MONTHS = {'فروردین': 1, 'اردیبهشت': 2, 'ادریبهشت': 2, 'خرداد': 3, 'تیر': 4, 'مرداد': 5, 'شهریور': 6,
          'مهر': 7, 'آبان': 8, 'آذر': 9, 'دی': 10, 'بهمن': 11, 'اسفند': 12}


def _clean(s):
    return re.sub(r'\s+', ' ', str(s).replace('ي', 'ی').replace('ك', 'ک').replace('‌', ' ')).strip()


def month_no(s):
    if not isinstance(s, str):
        return None
    s = _clean(s)
    for name, n in MONTHS.items():
        if s.startswith(name) or s.startswith(name.replace('ی', 'ي')):
            return n
    return None


def month_start(jy, jm):
    return jalali_to_gregorian(jy, jm, 1)


def cost_code(v):
    """1.0 -> '1', 1.3 -> '1.3', '1.3.2.1' -> '1.3.2.1', '—' -> 'TOTAL'"""
    if v is None:
        return None
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else repr(v)
    s = str(v).strip()
    if s in ('—', '-', '–'):
        return 'TOTAL'
    return re.sub(r'\.0$', '', s) or None


def _sheet(wb, name):
    for n in wb.sheets:
        if _clean(n) == _clean(name):
            return n
    return None


def parse_cost(path):
    wb = Workbook(path)
    out = {k: [] for k in ('Code', 'CBS', 'ActualMonthly', 'FinanceMonthly', 'ContractorInvoice',
                           'EVCurve', 'IncomeMonthly', 'Statement', 'ProjectFigure', 'ContractUnit')}
    notes = []
    codes = {}

    def add_code(code, name, order):
        if code and code not in codes:
            lvl = 0 if code == 'TOTAL' else code.count('.') + 1
            parent = None if lvl <= 1 else code.rsplit('.', 1)[0]
            codes[code] = {'CostCode': code, 'ParentCode': parent, 'Lvl': lvl, 'CostName': (name or code)[:200], 'SortOrder': order}

    # ---------------- CBS.
    sh = _sheet(wb, 'CBS.')
    if not sh:
        raise ParseError('sheet "CBS." not found')
    for r, c in wb.rows(sh, max_col=12, collect_errors=False):
        if r == 1:
            continue
        code = cost_code(c.get(1))
        name = txt(c.get(2))
        if code:
            add_code(code, name, r)
            out['CBS'].append({'CostCode': code, 'Weight': num(c.get(3)), 'BAC': num(c.get(4)), 'ACToDate': num(c.get(5)),
                               'EV': num(c.get(6)), 'CV': num(c.get(7)), 'CPI': num(c.get(8)), 'ACShare': num(c.get(9))})
        elif name and 'پیشرفت واقعی' in name:
            out['ProjectFigure'].append({'Item': 'Actual progress %', 'Value': num(c.get(3)), 'Currency': None, 'SourceCell': f'CBS.!C{r}'})
        elif name and 'بودجه مصرف' in name:
            out['ProjectFigure'].append({'Item': 'Budget consumed %', 'Value': num(c.get(3)), 'Currency': None, 'SourceCell': f'CBS.!C{r}'})
    tot = next((x for x in out['CBS'] if x['CostCode'] == 'TOTAL'), None)
    if tot:
        for k, item in (('BAC', 'Total BAC'), ('ACToDate', 'Total actual cost'), ('EV', 'Total EV'), ('CV', 'Total CV'), ('CPI', 'CPI')):
            out['ProjectFigure'].append({'Item': item, 'Value': tot[k], 'Currency': None if k == 'CPI' else 'CNY', 'SourceCell': 'CBS. total row'})

    # ---------------- AC-Monthly
    sh = _sheet(wb, 'AC-Monthly')
    grid = {}
    month_cols = {}
    last_month = None
    for r, c in wb.rows(sh, max_col=60, collect_errors=False):
        if r <= 2:
            grid[r] = c
            if r == 2:
                year = None
                for col in sorted(set(grid.get(1, {})) | set(c)):
                    y = num(grid.get(1, {}).get(col))
                    if y and 1390 < y < 1500:
                        year = int(y)
                    m = month_no(c.get(col))
                    if m and year:
                        month_cols[col] = (year, m)
            continue
        code = cost_code(c.get(1))
        if not code:
            continue
        add_code(code, txt(c.get(2)), 1000 + r)
        for col, (jy, jm) in month_cols.items():
            v = num(c.get(col))
            if v is None:
                continue
            ms = month_start(jy, jm)
            out['ActualMonthly'].append({'CostCode': code, 'JYear': jy, 'JMonth': jm, 'MonthStart': ms, 'DateKey': date_key(ms),
                                         'Amount': v, 'Currency': 'CNY'})
            if v != 0 and (last_month is None or (jy, jm) > last_month):
                last_month = (jy, jm)
    if not month_cols:
        raise ParseError('AC-Monthly: no Jalali month columns found in rows 1-2')
    notes.append(f'AC-Monthly: {len(month_cols)} months, last with cost {last_month}')

    # ---------------- EV
    sh = _sheet(wb, 'EV')
    if sh:
        year = None
        for r, c in wb.rows(sh, max_col=30, collect_errors=False):
            if r == 1 and num(c.get(10)):
                out['ProjectFigure'].append({'Item': 'Budget amount', 'Value': num(c.get(10)), 'Currency': 'CNY', 'SourceCell': 'EV!J1'})
            if r == 2 and num(c.get(1)):
                out['ProjectFigure'].append({'Item': 'Contract amount', 'Value': num(c.get(1)), 'Currency': 'CNY', 'SourceCell': 'EV!A2'})
            if r == 2 and num(c.get(24)):
                out['ProjectFigure'].append({'Item': 'Income CNY (year total)', 'Value': num(c.get(24)), 'Currency': 'CNY', 'SourceCell': 'EV!X2'})
            if r == 2 and num(c.get(26)):
                out['ProjectFigure'].append({'Item': 'Income IRR (year total)', 'Value': num(c.get(26)), 'Currency': 'IRR', 'SourceCell': 'EV!Z2'})
            d = from_serial(c.get(2)) if r >= 5 else None
            if d:
                out['EVCurve'].append({'DateKey': date_key(d), 'Date': d, 'CumPct': num(c.get(3)), 'IntervalPct': num(c.get(4)), 'EV': num(c.get(5))})
            t = c.get(20)
            if isinstance(t, str):
                m = month_no(t)
                y = re.search(r'1[34]\d\d', t)
                if y:
                    year = int(y.group())
                elif m == 1 and year:
                    year += 1
                if m and year:
                    ms = month_start(year, m)
                    out['IncomeMonthly'].append({'JYear': year, 'JMonth': m, 'MonthStart': ms, 'DateKey': date_key(ms),
                                                 'ActualCumPct': num(c.get(21)), 'IntervalPct': num(c.get(22)),
                                                 'ProgressDistPct': num(c.get(23)), 'IncomeCNY': num(c.get(24)),
                                                 'CNYRateIRR': num(c.get(25)), 'IncomeIRR': num(c.get(26))})

    # ---------------- واحد مالی (finance unit, IRR)
    sh = _sheet(wb, 'واحد مالی')
    if sh:
        cols = {}
        for r, c in wb.rows(sh, max_col=30, collect_errors=False):
            if r == 1:
                year, prev = 1404, 0
                for col in sorted(c):
                    m = month_no(c.get(col))
                    if m:
                        if m < prev:
                            year += 1
                        prev = m
                        cols[col] = (year, m)
                first = min(cols) if cols else None
                if first and cols[first][1] != 2:
                    notes.append('واحد مالی: first month is not اردیبهشت; year assumed 1404 for the first month')
                continue
            title = txt(c.get(2)) or txt(c.get(1))
            if not title or not cols:
                continue
            is_total = title.startswith('جمع')
            for col, (jy, jm) in cols.items():
                v = num(c.get(col))
                if v is None:
                    continue
                ms = month_start(jy, jm)
                out['FinanceMonthly'].append({'RowNo': r, 'CostTitle': title[:200], 'JYear': jy, 'JMonth': jm, 'MonthStart': ms,
                                              'DateKey': date_key(ms), 'Amount': v, 'Currency': 'IRR', 'IsTotal': is_total})

    # ---------------- امورقراردادها (contractor invoices)
    sh = next((n for n in wb.sheets if _clean(n).startswith('امورقرارداد')), None)
    if sh:
        hdr = None
        for r, c in wb.rows(sh, max_col=20, collect_errors=False):
            if hdr is None:
                hdr = {re.sub(r'\s', '', str(v)).lower(): col for col, v in c.items() if isinstance(v, str)}
                need = ('contractorname', 'cost', 'period', 'year')
                if not all(k in hdr for k in need):
                    raise ParseError(f'امورقراردادها: header {need} not found')
                continue
            g = lambda k: c.get(hdr[k]) if k in hdr else None
            name = txt(g('contractorname'))
            if not name:
                continue
            jy, jm = num(g('year')), month_no(g('period'))
            ms = month_start(int(jy), jm) if jy and jm else None
            unit = g('unit')
            out['ContractorInvoice'].append({
                'RowNo': r, 'ContractorName': name[:80], 'ContractNo': (txt(g('contractorpreno')) or '')[:40] or None,
                'InvoiceNo': (txt(g('invoiceno')) or '')[:20] or None, 'Discipline': (txt(g('discipline')) or '')[:60] or None,
                'UnitCode': (txt(unit) or '')[:20] or None, 'MainCost': num(g('maincost')), 'Cost': num(g('cost')),
                'Currency': (txt(g('currency')) or '')[:4] or None, 'JYear': int(jy) if jy else None, 'JMonth': jm,
                'MonthStart': ms, 'DateKey': date_key(ms) if ms else None})

    # ---------------- درآمد خالص (statements)
    sh = _sheet(wb, 'درآمد خالص')
    if sh:
        section = None
        for r, c in wb.rows(sh, max_col=30, collect_errors=False):
            desc = txt(c.get(3))
            if not desc:
                if r == 2:
                    pass
                continue
            if r <= 3 and num(c.get(4)) is not None:      # الحاقیه 57 (addendum amount)
                out['ProjectFigure'].append({'Item': 'Addendum: ' + desc[:60], 'Value': num(c.get(4)), 'Currency': 'CNY', 'SourceCell': f'درآمد خالص!D{r}'})
                continue
            if desc == 'شرح':
                continue
            if c.get(4) is None and c.get(5) is None:
                section = desc[:200]
                continue
            amount = num(c.get(4)) if not (isinstance(c.get(4), str) and c.get(4).startswith('#')) else None
            out['Statement'].append({'RowNo': r, 'Section': section, 'Description': desc[:300], 'Amount': amount,
                                     'Currency': (txt(c.get(5)) or '')[:20] or None, 'Note': (txt(c.get(6)) or '')[:100] or None,
                                     'ColH': num(c.get(8)), 'ColI': num(c.get(9)), 'ColX': num(c.get(24)), 'ColZ': num(c.get(26)),
                                     'Remark': (txt(c.get(18)) or '')[:300] or None, 'IsTotal': desc.startswith('مجموع')})

    # ---------------- Contract (client invoice): units and phase split
    sh = _sheet(wb, 'Contract')
    if sh:
        for r, c in wb.rows(sh, max_col=20, collect_errors=False):
            b, work = c.get(2), txt(c.get(3))
            if isinstance(b, str):
                bs = _clean(b)
                for key, item in (('Invoice No', 'Client invoice no'), ('Date', 'Client invoice date'),
                                  ('Work Period', 'Client invoice work period'), ('Contract No', 'Contract no')):
                    if bs.lower().startswith(key.lower()):
                        out['ProjectFigure'].append({'Item': item, 'Value': None, 'Currency': None, 'SourceCell': f'Contract!B{r}',
                                                     'TextValue': bs.split(':', 1)[-1].strip()[:200]})
                if bs.upper().startswith('CONTRACT PRICE'):
                    out['ProjectFigure'].append({'Item': 'Contract price (invoice)', 'Value': num(c.get(9)) or num(c.get(11)),
                                                 'Currency': 'CNY', 'SourceCell': f'Contract!I{r}'})
            if not work or r < 13:
                continue
            item = num(b)
            weight, price = num(c.get(8)), num(c.get(9))
            if item is not None and price is not None:              # one row per unit
                out['ContractUnit'].append({'RowNo': r, 'Kind': 'Unit', 'UnitCode': (txt(c.get(1)) or '')[:20] or None,
                                            'ItemNo': int(item), 'WorkName': work[:200], 'WeightPct': weight, 'PriceRMB': price,
                                            'PriceAltRMB': num(c.get(16)), 'ProgressPct': num(c.get(14))})
            elif item is None and price is not None and weight is not None and c.get(1) is None:   # phase split rows
                out['ContractUnit'].append({'RowNo': r, 'Kind': 'Phase', 'UnitCode': None, 'ItemNo': None, 'WorkName': work[:200],
                                            'WeightPct': weight, 'PriceRMB': price, 'PriceAltRMB': None, 'ProgressPct': None})

    # the IRR-per-CNY rate the file uses (AC-Monthly, below the table: a lone number 50,000 - 2,000,000)
    for r, c in wb.rows(_sheet(wb, 'AC-Monthly'), collect_errors=False):
        if r > 30:
            for col, v in c.items():
                if isinstance(v, float) and 50000 < v < 2000000 and num(c.get(col)) == v and len(c) <= 2:
                    out['ProjectFigure'].append({'Item': 'IRR per CNY (file rate)', 'Value': v, 'Currency': 'IRR',
                                                 'SourceCell': f'AC-Monthly!R{r}C{col}'})
                    break

    out['Code'] = list(codes.values())
    if last_month is None:
        raise ParseError('AC-Monthly: no month with actual cost')
    ny, nm = (last_month[0] + 1, 1) if last_month[1] == 12 else (last_month[0], last_month[1] + 1)
    data_date = month_start(ny, nm) - dt.timedelta(days=1)       # last day of the last month with cost
    notes.append(f'data date {data_date} = end of Jalali {last_month[0]}/{last_month[1]:02d}')
    return data_date, out, notes


def _values(rows, cols):
    return ',\n'.join('(' + ', '.join(db.lit(r.get(k)) for k in cols) + ')' for r in rows)


def load_cost(path, name, log, dry=False, file_path=None, sha1=None):
    data_date, out, notes = parse_cost(path)
    log('Cost ' + str(data_date) + ' ' + name + ': ' + ', '.join(f'{k}={len(v)}' for k, v in out.items()))
    for n in notes:
        log('   note: ' + n)
    if dry:
        return True
    st = os.stat(file_path or path)
    sql = ['SET NOCOUNT ON; SET XACT_ABORT ON;', 'BEGIN TRAN;',
           f"DECLARE @Old int = (SELECT SnapshotID FROM dim.Snapshot WHERE SourceType = 'Cost' AND DataDate = {db.lit(data_date)});",
           'IF @Old IS NOT NULL BEGIN'] + \
          [f'  DELETE cost.{t} WHERE SnapshotID = @Old;' for t in ('CBS', 'ActualMonthly', 'FinanceMonthly', 'ContractorInvoice',
                                                                    'EVCurve', 'IncomeMonthly', 'Statement', 'ProjectFigure', 'ContractUnit')] + \
          ['  DELETE dim.Snapshot WHERE SnapshotID = @Old;', 'END;',
           'INSERT dim.Snapshot (SourceType, DataDate, DateKey, DateInFile, FileName, FilePath, FileModified, FileSizeKB, FileSHA1, Notes) VALUES '
           f"('Cost', {db.lit(data_date)}, {date_key(data_date)}, {db.lit(data_date)}, {db.lit(name)}, {db.lit(file_path)}, "
           f"{db.lit(dt.datetime.fromtimestamp(st.st_mtime).replace(microsecond=0))}, {st.st_size // 1024}, {db.lit(sha1)}, "
           f"{db.lit('; '.join(notes)[:400])});",
           'DECLARE @SID int = SCOPE_IDENTITY();']
    # codes: insert new ones, refresh names
    if out['Code']:
        sql.append('MERGE cost.Code AS t USING (VALUES\n' + _values(out['Code'], ('CostCode', 'ParentCode', 'Lvl', 'CostName', 'SortOrder')) +
                   '\n) AS s (CostCode, ParentCode, Lvl, CostName, SortOrder) ON t.CostCode = s.CostCode '
                   'WHEN MATCHED THEN UPDATE SET CostName = s.CostName, ParentCode = s.ParentCode, Lvl = s.Lvl, SortOrder = s.SortOrder '
                   'WHEN NOT MATCHED THEN INSERT VALUES (s.CostCode, s.ParentCode, s.Lvl, s.CostName, s.SortOrder);')
    specs = {
        'CBS': ('CostCode', 'Weight', 'BAC', 'ACToDate', 'EV', 'CV', 'CPI', 'ACShare'),
        'ActualMonthly': ('CostCode', 'JYear', 'JMonth', 'MonthStart', 'DateKey', 'Amount', 'Currency'),
        'FinanceMonthly': ('RowNo', 'CostTitle', 'JYear', 'JMonth', 'MonthStart', 'DateKey', 'Amount', 'Currency', 'IsTotal'),
        'ContractorInvoice': ('RowNo', 'ContractorName', 'ContractNo', 'InvoiceNo', 'Discipline', 'UnitCode', 'MainCost', 'Cost',
                              'Currency', 'JYear', 'JMonth', 'MonthStart', 'DateKey'),
        'EVCurve': ('DateKey', 'Date', 'CumPct', 'IntervalPct', 'EV'),
        'IncomeMonthly': ('JYear', 'JMonth', 'MonthStart', 'DateKey', 'ActualCumPct', 'IntervalPct', 'ProgressDistPct',
                          'IncomeCNY', 'CNYRateIRR', 'IncomeIRR'),
        'Statement': ('RowNo', 'Section', 'Description', 'Amount', 'Currency', 'Note', 'ColH', 'ColI', 'ColX', 'ColZ', 'Remark', 'IsTotal'),
        'ProjectFigure': ('Item', 'Value', 'Currency', 'SourceCell', 'TextValue'),
        'ContractUnit': ('RowNo', 'Kind', 'UnitCode', 'ItemNo', 'WorkName', 'WeightPct', 'PriceRMB', 'PriceAltRMB', 'ProgressPct'),
    }
    for t, cols in specs.items():
        rows = out[t]
        if t == 'ProjectFigure':     # one value per item
            seen = {}
            for x in rows:
                seen.setdefault(x['Item'], x)
            rows = list(seen.values())
        for i in range(0, len(rows), 900):     # INSERT ... VALUES takes at most 1000 rows
            sql.append(f'INSERT cost.{t} (SnapshotID, {", ".join(cols)}) SELECT @SID, * FROM (VALUES\n' +
                       _values(rows[i:i + 900], cols) + f'\n) AS v ({", ".join(cols)});')
    # contractor id from the name (aliases, then known spellings)
    sql.append("UPDATE i SET ContractorID = COALESCE(al.ContractorID, CASE WHEN i.ContractorName LIKE 'Sol%' OR i.ContractorName LIKE 'Sou%' THEN 3 "
               "WHEN i.ContractorName LIKE '%Farj%' OR i.ContractorName LIKE 'Sekaf%' THEN 4 WHEN i.ContractorName LIKE 'Ehd%' THEN 5 "
               "WHEN i.ContractorName LIKE 'Exir%' THEN 6 WHEN i.ContractorName LIKE 'IGC%' THEN 7 END) "
               "FROM cost.ContractorInvoice i LEFT JOIN dim.ContractorAlias al ON al.Alias = i.ContractorName WHERE i.SnapshotID = @SID;")
    sql += ['COMMIT;', 'SELECT @SID;']
    tmp = os.path.join(os.path.dirname(path), 'cost_load.sql')
    with open(tmp, 'w', encoding='utf-8-sig') as f:
        f.write('\n'.join(sql) + '\n')
    db.run_file(tmp)
    log(f'   loaded Cost snapshot for {data_date}')
    return True
