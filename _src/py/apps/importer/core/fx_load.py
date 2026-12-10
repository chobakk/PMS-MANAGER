# Daily yuan rate (rial per 1 CNY, free market) from tgju.org into PPC_Soleh, table fx.Rate (sql\07_fx.sql).
# Standard library only.  Run from the Importer source folder:
#   python -I fx_load.py              # daily: newest 60 trading days (fills gaps after missed runs)
#   python -I fx_load.py --full       # whole history (2014 on, ~3,200 days)
#   python -I fx_load.py --dry-run    # read and check, write nothing
# Rows are upserted (MERGE on Currency + Source + date), so running it twice a day is harmless.
# The page data is treated as untrusted text: only dates and numbers are taken, each checked before use.
import datetime, json, os, re, subprocess, sys, tempfile, time, urllib.request

SERVER, DB = r".\DATABASE_POWERBI", "PPC_Soleh"
HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, "loads", "fx_log.txt")
API = ("https://api.tgju.org/v1/market/indicator/summary-table-data/{code}"
       "?lang=fa&order_dir=desc&start={start}&length={length}")
SOURCES = [("CNY", "price_cny", "Free")]          # (currency, tgju code, market)
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) PPC-RateReader/1.0",
           "Referer": "https://www.tgju.org/profile/price_cny/history"}
MIN_RATE, MAX_RATE = 1_000, 50_000_000           # sanity range, rial per unit

_num = re.compile(r"-?[\d,]+(?:\.\d+)?")
_tag = re.compile(r"<[^>]+>")


def log(msg):
    line = f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}  {msg}"
    print(line)
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def to_num(cell):
    """'402,900' -> 402900.0 ; '<span class="low">7100</span>' -> -7100.0 ; '-' -> None"""
    if cell is None:
        return None
    s = str(cell)
    sign = -1 if 'class="low"' in s else 1
    t = _tag.sub("", s).replace("%", "").strip()
    m = _num.fullmatch(t)
    if not m:
        return None
    return sign * abs(float(t.replace(",", "")))


def fetch(code, start, length, tries=3):
    url = API.format(code=code, start=start, length=length)
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=40) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # network hiccup: wait and retry
            if i == tries - 1:
                raise
            time.sleep(5 * (i + 1))


def parse_rows(data):
    out = []
    for row in data:
        if not isinstance(row, list) or len(row) < 7:
            continue
        try:
            d = datetime.date(*map(int, str(row[6]).strip().split("/")))
        except Exception:
            continue
        o, lo, hi, cl = (to_num(row[i]) for i in range(4))
        if cl is None or not (MIN_RATE <= cl <= MAX_RATE):
            continue
        out.append(dict(RateDate=d.isoformat(), OpenIRR=o, LowIRR=lo, HighIRR=hi, CloseIRR=cl,
                        ChangeIRR=to_num(row[4]), ChangePct=to_num(row[5])))
    return out


def read_source(code, full):
    rows, start, page = [], 0, (500 if full else 60)
    while True:
        d = fetch(code, start, page)
        chunk = parse_rows(d.get("data") or [])
        rows += chunk
        total = d.get("recordsTotal") or 0
        start += page
        if not full or not d.get("data") or start >= total:
            break
        time.sleep(1)                              # be polite to the site
    return rows, total


def sqlv(v):
    return "NULL" if v is None else (repr(float(v)) if isinstance(v, (int, float)) else "'" + str(v).replace("'", "''") + "'")


def write(cur, src, market, rows):
    L = ["SET NOCOUNT ON; SET XACT_ABORT ON; BEGIN TRAN;",
         "DECLARE @n TABLE (RateDate date PRIMARY KEY, OpenIRR float, LowIRR float, HighIRR float, CloseIRR float,"
         " ChangeIRR float, ChangePct float);"]
    cols = ["RateDate", "OpenIRR", "LowIRR", "HighIRR", "CloseIRR", "ChangeIRR", "ChangePct"]
    seen = set()
    rows = [r for r in rows if not (r["RateDate"] in seen or seen.add(r["RateDate"]))]
    for i in range(0, len(rows), 500):
        L.append("INSERT @n VALUES " + ",".join("(" + ",".join(sqlv(r[c]) for c in cols) + ")" for r in rows[i:i + 500]) + ";")
    L.append(f"""MERGE fx.Rate t USING @n s ON t.Currency = '{cur}' AND t.Source = '{src}' AND t.RateDate = s.RateDate
WHEN MATCHED AND (t.CloseIRR <> s.CloseIRR OR ISNULL(t.HighIRR,-1) <> ISNULL(s.HighIRR,-1) OR ISNULL(t.LowIRR,-1) <> ISNULL(s.LowIRR,-1))
  THEN UPDATE SET OpenIRR = s.OpenIRR, LowIRR = s.LowIRR, HighIRR = s.HighIRR, CloseIRR = s.CloseIRR,
                  ChangeIRR = s.ChangeIRR, ChangePct = s.ChangePct, LoadedAt = SYSDATETIME()
WHEN NOT MATCHED THEN INSERT (Currency, Source, Market, RateDate, OpenIRR, LowIRR, HighIRR, CloseIRR, ChangeIRR, ChangePct)
  VALUES ('{cur}', '{src}', '{market}', s.RateDate, s.OpenIRR, s.LowIRR, s.HighIRR, s.CloseIRR, s.ChangeIRR, s.ChangePct)
OUTPUT $action INTO @a;""")
    L.insert(2, "DECLARE @a TABLE (act nvarchar(10));")
    L += ["COMMIT;",
          "SELECT CONCAT('inserted ', ISNULL(SUM(CASE WHEN act='INSERT' THEN 1 ELSE 0 END), 0), ', updated ', "
          "ISNULL(SUM(CASE WHEN act='UPDATE' THEN 1 ELSE 0 END), 0)) FROM @a;"]
    f = tempfile.NamedTemporaryFile("w", suffix=".sql", delete=False, encoding="utf-8")
    f.write("\n".join(L)); f.close()
    try:
        r = subprocess.run(["sqlcmd", "-S", SERVER, "-E", "-C", "-d", DB, "-b", "-h", "-1", "-W", "-i", f.name],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
    finally:
        os.unlink(f.name)
    if r.returncode != 0:
        raise RuntimeError((r.stdout + r.stderr).strip())
    return r.stdout.strip()


def main():
    full, dry = "--full" in sys.argv, "--dry-run" in sys.argv
    ok = True
    for cur, code, market in SOURCES:
        src = f"tgju:{code}"
        try:
            rows, total = read_source(code, full)
            if not rows:
                raise RuntimeError("no usable rows (page format changed?)")
            newest = max(r["RateDate"] for r in rows)
            last = next(r for r in rows if r["RateDate"] == newest)
            msg = f"[fx] {cur} {src}: read {len(rows)} of {total} days, newest {newest} close {last['CloseIRR']:,.0f} IRR"
            if dry:
                log(msg + " (dry run, nothing written)")
                continue
            log(msg + "; " + write(cur, src, market, rows))
        except Exception as e:
            ok = False
            log(f"[fx] {cur} {src}: FAILED, nothing written: {e}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
