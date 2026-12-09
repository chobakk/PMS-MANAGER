# SUPERSEDED 2026-11-05 - do not use. The cost file is loaded by load.py (type 'Cost'), which owns schema cost and
# sql\06_cost.sql. This script's table layout no longer matches the database. Kept only because files are not deleted.
# Load the cost workbook "AC - Monthly.xlsx" into PPC_Soleh, schema cost (see sql\06_cost.sql).
# Standard library only. Uses its own tables (no stg.*), one transaction per file.
#   python -I cost_load.py "Z:\...\Data\AC - Monthly.xlsx" [--dry-run]
# Loading the same file content again (same SHA1) replaces that snapshot; a changed file adds a new snapshot, and the
# rpt.Cost* views always show the newest one.
import hashlib, os, shutil, subprocess, sys, tempfile, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ppc.xlsx import Workbook, col_no  # noqa: E402

SERVER, DB = r".\DATABASE_POWERBI", "PPC_Soleh"
HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, "loads", "load_log.txt")

JMONTHS = {'فروردین': 1, 'اردیبهشت': 2, 'ادریبهشت': 2, 'خرداد': 3, 'تیر': 4, 'مرداد': 5, 'شهریور': 6, 'مهر': 7,
           'آبان': 8, 'آذر': 9, 'دی': 10, 'بهمن': 11, 'اسفند': 12}


def jmonth(v):
    if not isinstance(v, str):
        return None
    v = v.strip().replace('\u200c', '').replace('ي', 'ی').replace('ك', 'ک')
    for k, n in JMONTHS.items():
        if v.startswith(k.replace('\u200c', '')):
            return n
    return None


def num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def txt(v):
    if v is None or v == '':
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).strip()
    return s or None


def code_of(v):
    """CBS code as text: 1.0 -> '1', 1.1 -> '1.1', '1.3.2' stays."""
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else repr(round(v, 4)).rstrip('0').rstrip('.')
    s = txt(v)
    return s


def parent_of(code):
    return code.rsplit('.', 1)[0] if code and '.' in code else None


def serial_to_date(v):
    return (datetime.date(1899, 12, 30) + datetime.timedelta(days=int(v))) if num(v) else None


def rows(wb, sheet, max_col=40):
    return {r: {c: v for c, v in cells.items() if v not in (None, '')} for r, cells in wb.rows(sheet, max_col=max_col, collect_errors=False)}


def g(row, letters):
    return row.get(col_no(letters))


def find_sheet(wb, name):
    for s in wb.sheets:
        if s.strip() == name.strip():
            return s
    raise SystemExit(f"sheet '{name}' not found; sheets are {list(wb.sheets)}")


def parse(path):
    wb = Workbook(path)
    out = {k: [] for k in ('Header', 'CBS', 'ACMonthly', 'EVCurve', 'ProgressIncome', 'FinanceMonthly', 'ContractPrice',
                           'ContractorInvoice', 'Statement')}
    notes = []

    # ---- AC-Monthly: CBS rows + monthly AC.  Row 1 = year labels over the month block, row 2 = month names.
    sh = find_sheet(wb, 'AC-Monthly')
    R = rows(wb, sh, 60)
    hdr1, hdr2 = R.get(1, {}), R.get(2, {})
    if 'BAC' not in str(g(hdr1, 'D')) or '(AC)' not in str(g(hdr1, 'G')):
        raise SystemExit(f"AC-Monthly header changed: D1={g(hdr1, 'D')!r} G1={g(hdr1, 'G')!r}")
    months, year = [], None
    for c in sorted(hdr2):
        if c < col_no('H'):
            continue
        if num(hdr1.get(c)):
            year = int(hdr1[c])
        m = jmonth(hdr2[c])
        if m and year:
            months.append((c, year, m))
    for r in sorted(R):
        if r < 3:
            continue
        row = R[r]
        name = txt(g(row, 'B'))
        if not name:
            continue
        raw = g(row, 'A')
        is_total = raw in ('—', '-', None) and 'جمع' in name
        code = 'TOTAL' if is_total else code_of(raw)
        if not code:
            continue
        lvl = 0 if is_total else code.count('.') + 1
        out['CBS'].append(dict(RowNo=r, Code=code, ParentCode=None if is_total else parent_of(code), Lvl=lvl, Name=name,
                               Weight=num(g(row, 'C')), BAC=num(g(row, 'D')), AC1404=num(g(row, 'E')),
                               AC1405=num(g(row, 'F')), ACToDate=num(g(row, 'G')), IsTotal=int(is_total)))
        for c, y, m in months:
            v = num(row.get(c))
            if v is not None:
                out['ACMonthly'].append(dict(Code=code, JYear=y, JMonth=m, AC=v))
    rate = num(g(R.get(37, {}), 'V'))
    if rate:
        out['Header'].append(dict(Item='CNYRateIRR', NumValue=rate, TextValue='AC-Monthly!V37'))
    notes.append(f"AC-Monthly: {len(out['CBS'])} CBS rows, {len(months)} months")

    # ---- EV: A=date, C=cum %, D=interval %, E=EV ; A2 contract price, J1 budget ; T..Z monthly progress / income
    sh = find_sheet(wb, 'EV')
    R = rows(wb, sh, 30)
    if num(g(R.get(2, {}), 'A')):
        out['Header'].append(dict(Item='ContractPriceRMB', NumValue=g(R[2], 'A'), TextValue=txt(g(R[2], 'B'))))
    if num(g(R.get(1, {}), 'J')):
        out['Header'].append(dict(Item='BudgetRMB', NumValue=g(R[1], 'J'), TextValue=txt(g(R[1], 'K'))))
    for r in sorted(R):
        row = R[r]
        d = serial_to_date(g(row, 'A')) if r >= 5 else None
        if d and num(g(row, 'E')):
            out['EVCurve'].append(dict(EVDate=d.isoformat(), CumPct=num(g(row, 'C')), IntervalPct=num(g(row, 'D')), EV=num(g(row, 'E'))))
    # monthly block: T = month (row 3 'اسفند 1403', then months of the income year in row 1 header X '1404 Income')
    inc_year = 1404
    hx = txt(g(R.get(1, {}), 'X')) or ''
    for tok in hx.split():
        if tok.isdigit() and len(tok) == 4:
            inc_year = int(tok)
    for r in sorted(R):
        row = R[r]
        t = txt(g(row, 'T'))
        m = jmonth(t)
        if not m or r < 3:
            continue
        y = inc_year
        parts = (t or '').split()
        if len(parts) > 1 and parts[-1].isdigit():
            y = int(parts[-1])
        out['ProgressIncome'].append(dict(JYear=y, JMonth=m, ActualPctCum=num(g(row, 'U')), IntervalPct=num(g(row, 'V')),
                                          ShareOfYear=num(g(row, 'W')), IncomeCNY=num(g(row, 'X')),
                                          CNYRateIRR=num(g(row, 'Y')), IncomeIRR=num(g(row, 'Z'))))
    notes.append(f"EV: {len(out['EVCurve'])} EV points, {len(out['ProgressIncome'])} monthly income rows")

    # ---- finance unit (IRR per cost title per month). Months C..Q from row 1; the first فروردین starts the next year.
    sh = find_sheet(wb, 'واحد مالی')
    R = rows(wb, sh, 25)
    hdr = R.get(1, {})
    fm, y = [], 1404
    for c in sorted(hdr):
        m = jmonth(hdr[c])
        if c >= col_no('C') and m:
            if m == 1 and fm:
                y += 1
            fm.append((c, y, m))
    for r in sorted(R):
        if r < 2:
            continue
        row = R[r]
        title = txt(g(row, 'B')) or txt(g(row, 'A'))
        if not title:
            continue
        for c, yy, m in fm:
            v = num(row.get(c))
            if v is not None:
                out['FinanceMonthly'].append(dict(RowNo=r, Title=title, JYear=yy, JMonth=m, AmountIRR=v))
    notes.append(f"finance: {len(fm)} months, starting year {1404}")

    # ---- Contract: unit price table (A unit, B item, C work, H weight, I price RMB, N progress); rows 16-19 phase split
    sh = find_sheet(wb, 'Contract')
    R = rows(wb, sh, 20)
    for r in sorted(R):
        row = R[r]
        work = txt(g(row, 'C'))
        if not work or r < 14:
            continue
        item = num(g(row, 'B'))
        price = num(g(row, 'I')) or num(g(row, 'P'))
        if item:
            out['ContractPrice'].append(dict(RowNo=r, Kind='Unit', ItemNo=int(item), UnitCode=txt(g(row, 'A')), WorkName=work,
                                             WeightPct=num(g(row, 'H')), PriceRMB=price, ProgressPct=num(g(row, 'N'))))
        elif num(g(row, 'H')) and price and r <= 19:
            out['ContractPrice'].append(dict(RowNo=r, Kind='Phase', ItemNo=None, UnitCode=None, WorkName=work,
                                             WeightPct=num(g(row, 'H')), PriceRMB=price, ProgressPct=None))

    # ---- contractor invoices (امورقراردادها), header row 1
    sh = find_sheet(wb, 'امورقراردادها')
    R = rows(wb, sh, 12)
    h = {txt(v): c for c, v in R.get(1, {}).items()}
    need = ['ContractorName', 'ContractorPreNo', 'InvoiceNo', 'Discipline', 'Unit', 'Main Cost', 'Cost', 'Currency', 'Period', 'Year']
    miss = [n for n in need if n not in h]
    if miss:
        raise SystemExit(f"invoice sheet: headers missing {miss}")
    for r in sorted(R):
        if r < 2:
            continue
        row = R[r]
        if not txt(row.get(h['ContractorName'])):
            continue
        out['ContractorInvoice'].append(dict(
            RowNo=r, ContractorName=txt(row.get(h['ContractorName'])), ContractNo=txt(row.get(h['ContractorPreNo'])),
            InvoiceNo=txt(row.get(h['InvoiceNo'])), Discipline=txt(row.get(h['Discipline'])), UnitCode=txt(row.get(h['Unit'])),
            MainCost=num(row.get(h['Main Cost'])), Cost=num(row.get(h['Cost'])), Currency=txt(row.get(h['Currency'])),
            JYear=int(num(row.get(h['Year']))) if num(row.get(h['Year'])) else None, JMonth=jmonth(row.get(h['Period']))))

    # ---- statements / income (درآمد خالص): C description, D amount, E currency, F gross/net; section = last title row
    sh = find_sheet(wb, 'درآمد خالص')
    R = rows(wb, sh, 10)
    section = None
    for r in sorted(R):
        row = R[r]
        d, a = txt(g(row, 'C')), g(row, 'D')
        if d and a is None and not txt(g(row, 'E')):
            section = d
            continue
        if not d or d == 'شرح':
            continue
        out['Statement'].append(dict(RowNo=r, Section=section, Description=d, Amount=num(a),
                                     Currency=txt(g(row, 'E')), Basis=txt(g(row, 'F'))))
    notes.append(f"contract rows {len(out['ContractPrice'])}, invoices {len(out['ContractorInvoice'])}, "
                 f"statements {len(out['Statement'])}")
    return out, notes


def sqlval(v):
    if v is None:
        return 'NULL'
    if isinstance(v, (int, float)):
        return repr(float(v)) if isinstance(v, float) else str(v)
    return "N'" + str(v).replace("'", "''") + "'"


def build_sql(path, sha, data, notes):
    st = os.stat(path)
    mod = datetime.datetime.fromtimestamp(st.st_mtime).strftime('%Y-%m-%dT%H:%M:%S')
    L = ["SET NOCOUNT ON; SET XACT_ABORT ON;", "BEGIN TRAN;",
         f"DECLARE @sha char(40) = '{sha}', @id int;",
         "SELECT @id = SnapshotID FROM cost.Snapshot WHERE FileSHA1 = @sha;",
         "IF @id IS NOT NULL BEGIN"]
    for t in ('Header', 'CBS', 'ACMonthly', 'EVCurve', 'ProgressIncome', 'FinanceMonthly', 'ContractPrice', 'ContractorInvoice', 'Statement'):
        L.append(f"  DELETE cost.{t} WHERE SnapshotID = @id;")
    L.append("  DELETE cost.Snapshot WHERE SnapshotID = @id; END;")
    L.append("INSERT cost.Snapshot (FileName, FilePath, FileModified, FileSHA1, Notes) VALUES ("
             f"{sqlval(os.path.basename(path))}, {sqlval(path)}, '{mod}', @sha, {sqlval('; '.join(notes))});")
    L.append("SET @id = SCOPE_IDENTITY();")
    for t, recs in data.items():
        for i in range(0, len(recs), 200):
            chunk = recs[i:i + 200]
            cols = list(chunk[0])
            L.append(f"INSERT cost.{t} (SnapshotID, {', '.join(cols)}) VALUES")
            L.append(",\n".join("(@id, " + ", ".join(sqlval(rr[c]) for c in cols) + ")" for rr in chunk) + ";")
    L += ["COMMIT;", "SELECT 'loaded as cost SnapshotID ' + CAST(@id AS varchar(10));"]
    return "\n".join(L)


def log(msg):
    line = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}  {msg}"
    print(line)
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(line + "\n")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    dry = '--dry-run' in sys.argv
    if len(args) != 1:
        raise SystemExit(__doc__ or 'usage: python -I cost_load.py <AC - Monthly.xlsx> [--dry-run]')
    src = os.path.abspath(args[0])
    tmpdir = tempfile.mkdtemp(prefix='costload_')
    tmp = os.path.join(tmpdir, 'cost.xlsx')
    shutil.copy2(src, tmp)                       # read a copy: the original can stay open in Excel
    sha = hashlib.sha1(open(tmp, 'rb').read()).hexdigest()
    data, notes = parse(tmp)
    log(f"[cost] {src}: " + "; ".join(notes))
    for t, recs in data.items():
        print(f"   {t}: {len(recs)} rows")
    if dry:
        log("[cost] dry run, nothing written")
        return
    sqlfile = os.path.join(tmpdir, 'load.sql')
    open(sqlfile, 'w', encoding='utf-8').write(build_sql(src, sha, data, notes))
    r = subprocess.run(['sqlcmd', '-S', SERVER, '-E', '-C', '-d', DB, '-b', '-i', sqlfile], capture_output=True, text=True,
                       encoding='utf-8', errors='replace')
    if r.returncode != 0:
        log(f"[cost] LOAD FAILED (nothing written): {r.stdout.strip()} {r.stderr.strip()}")
        raise SystemExit(1)
    log(f"[cost] {r.stdout.strip()}")
    shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == '__main__':
    main()
