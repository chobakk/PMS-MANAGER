"""SQL Server access (no Python drivers needed).

Two ways to talk to the server:
  - sqlcmd + bcp (the PPC PC itself: Windows login, local instance) - the original way
  - tools\\ppcsql.exe, a small helper on the SQL client built into Windows (.NET Framework) - used when a saved
    connection (conn.json) exists, e.g. on a PC other than the PPC PC, so nothing has to be installed there.
Saved connection (added 2026-11-11): conn.json in the data folder (PPC_DATA, else loads\\) or next to the app:
  {"server": ".\\\\DATABASE_POWERBI", "database": "PPC_Soleh", "auth": "windows" | "sql", "user": "...", "pw": "<scrambled>"}
A SQL-login password is encrypted with Windows DPAPI (only the same Windows user on the same PC can read it).
Best: auth "windows" - each person's own domain account, nothing is saved at all.
"""
import base64, datetime as dt, json, os, queue, shutil, subprocess

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.environ.get('PPC_DATA') or os.path.join(APP_DIR, 'loads')
HELPER = os.path.join(APP_DIR, 'tools', 'ppcsql.exe')
NOWIN = 0x08000000 if os.name == 'nt' else 0
_KEY = b'SolehIran-PMS-Manager'


def _dpapi(data, protect):
    """Windows DPAPI, bound to the signed-in Windows user: the saved file is useless on any other account or PC"""
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]
    buf = ctypes.create_string_buffer(data, len(data))
    inb, outb = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), BLOB()
    f = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    if not f(ctypes.byref(inb), None, None, None, None, 0, ctypes.byref(outb)):
        raise OSError('the saved password cannot be read by this Windows account')
    try:
        return ctypes.string_at(outb.pbData, outb.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(outb.pbData)


def scramble(pw):
    """encrypt a password for conn.json (DPAPI, current Windows user)"""
    if not pw:
        return ''
    return 'dp:' + base64.b64encode(_dpapi(pw.encode('utf-8'), True)).decode('ascii')


def unscramble(s):
    if not s:
        return ''
    if s.startswith('dp:'):
        return _dpapi(base64.b64decode(s[3:]), False).decode('utf-8')
    b = base64.b64decode(s)      # old files (before 2026-11-24): weak XOR - re-saved as DPAPI on the next Save
    return bytes(c ^ _KEY[i % len(_KEY)] for i, c in enumerate(b)).decode('utf-8')


def conn_paths():
    return [os.environ.get('PPC_CONN_FILE') or '', os.path.join(DATA_DIR, 'conn.json'), os.path.join(APP_DIR, 'conn.json')]


def load_conn():
    """the saved connection, or None (= this PC's own instance with the Windows login, through sqlcmd)"""
    for p in conn_paths():
        if p and os.path.exists(p):
            try:
                c = json.load(open(p, encoding='utf-8-sig'))
                c['_file'] = p
                return c
            except Exception:
                pass
    return None


def save_conn(c, path=None):
    path = path or os.path.join(DATA_DIR, 'conn.json')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    keep = {k: v for k, v in c.items() if not k.startswith('_')}
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(keep, f, indent=1)
    return path


def conn_string(c, timeout=60):      # PMS MANAGER: a busy PC can take 20-50 s for the first sign-in
    s = (f"Data Source={c.get('server') or r'DESKTOP-F1N473V.SIA.Local\DATABASE_SOLE'};Initial Catalog={c.get('database') or 'PPC_Soleh'};"
         f"Encrypt=True;TrustServerCertificate=True;Connect Timeout={int(timeout)};Application Name=PMS MANAGER Importer;")
    if (c.get('auth') or 'windows') == 'sql':
        pw = unscramble(c.get('pw', '')).replace('"', '""')
        return s + f"User ID={c.get('user', '')};Password=\"{pw}\";"
    return s + 'Integrated Security=SSPI;'


CONN = load_conn()
SERVER = os.environ.get('PPC_SERVER') or (CONN or {}).get('server') or r'DESKTOP-F1N473V.SIA.Local\DATABASE_SOLE'
DATABASE = os.environ.get('PPC_DB') or (CONN or {}).get('database') or 'PPC_Soleh'
# Phase 1 (PPC_PHASE=1) always has its own database - never PPC_Soleh (see ppc\phase.py)
from . import phase as _phase  # noqa: E402
if _phase.IS_P1:
    DATABASE = _phase.INFO['database']
# helper when a connection is saved, when asked for, or when sqlcmd is not installed
USE_HELPER = os.path.exists(HELPER) and (CONN is not None or os.environ.get('PPC_DB_CLIENT') == 'helper'
                                         or shutil.which('sqlcmd') is None)


def _env(database=None):
    c = dict(CONN or {'server': SERVER, 'auth': 'windows'})
    c['database'] = database or DATABASE
    return dict(os.environ, PPC_CONN=conn_string(c))


def describe():
    c = CONN or {}
    who = f"SQL login {c.get('user')}" if c.get('auth') == 'sql' else 'Windows login'
    return f"{SERVER} / {DATABASE} ({who}, {'built-in Windows SQL client' if USE_HELPER else 'sqlcmd'})"


def candidates(c):
    """addresses to try for the PPC PC, best first: the one that worked last time, the saved name, the same with the
    port, the IP address of the build, then the same instance on any PC that answers on the network"""
    out = []
    last = os.path.join(DATA_DIR, 'last_server.txt')
    if os.path.exists(last):
        out.append(open(last, encoding='utf-8').read().strip())
    out.append(c.get('server') or '')
    out += c.get('alts') or []
    return [x for i, x in enumerate(out) if x and x not in out[:i]]


def connect_best(progress=lambda s: None, discover=False):
    """for a saved connection (a PC other than the PPC PC): find an address of the PPC PC that answers, use it from now on.
    Returns (ok, text)."""
    global SERVER
    if not CONN:
        return True, 'local'
    tried = []
    for srv in candidates(CONN):
        progress(f'trying {srv} ...')
        ok, txt = test_conn(dict(CONN, server=srv), timeout=6)
        tried.append(srv)
        if ok:
            _use(srv)
            return True, txt
    if discover and os.path.exists(HELPER):
        progress('searching the network for the PPC database ...')
        inst = (CONN.get('server') or '').split('\\')[-1].split(',')[0].upper()
        try:
            r = subprocess.run([HELPER, 'discover'], capture_output=True, text=True, encoding='utf-8', errors='replace',
                               creationflags=NOWIN, timeout=60)
            found = [l.split('\t')[0] for l in r.stdout.splitlines() if l.strip()]
        except Exception:
            found = []
        for srv in sorted(found, key=lambda s: (inst not in s.upper(), s)):
            if srv in tried:
                continue
            progress(f'trying {srv} ...')
            ok, txt = test_conn(dict(CONN, server=srv), timeout=6)
            if ok:
                _use(srv)
                return True, txt
    return False, 'the PPC PC did not answer (tried ' + ', '.join(tried) + (' and a network search)' if discover else ')')


def _use(srv):
    global SERVER
    SERVER = srv
    CONN['server'] = srv
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(os.path.join(DATA_DIR, 'last_server.txt'), 'w', encoding='utf-8') as f:
            f.write(srv)
    except OSError:
        pass


def test_conn(c, timeout=20):
    """(ok, text) for a connection dict, without saving it"""
    if not os.path.exists(HELPER):
        return False, f'helper missing: {HELPER}'
    env = dict(os.environ, PPC_CONN=conn_string(c, timeout))
    r = subprocess.run([HELPER, 'ping'], capture_output=True, text=True, encoding='utf-8', errors='replace', env=env,
                       creationflags=NOWIN, timeout=timeout + 40)
    out = (r.stdout + r.stderr).strip()
    if r.returncode == 0:
        p = out.split('\t')
        return True, f'connected to {p[0]} / {p[1]} as {p[2]} (SQL Server {p[3] if len(p) > 3 else "?"})'
    return False, out[-600:]


def query_secret(sql, database=None):
    """run SQL that holds a password: always through the helper with the SQL on stdin, never on a command line
    (this PC's own Windows login unless a connection is saved)"""
    return [line.split('\t') for line in _helper('SET NOCOUNT ON; ' + sql, database).splitlines() if line.strip() != '']


class SqlError(RuntimeError):
    pass


_IDLE, _OLD_HELPER = queue.SimpleQueue(), []      # helper processes kept running (ppcsql serve), one per query at a time


def _helper(sql, database=None):
    """the helper's text output of sql; a kept-running helper answers in milliseconds, a new connection costs ~2.5 s"""
    env = _env(database)
    if not _OLD_HELPER:
        p = None
        while p is None:
            try:
                cs, p = _IDLE.get_nowait()
            except queue.Empty:
                cs, p = env['PPC_CONN'], subprocess.Popen([HELPER, 'serve'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                                          stderr=subprocess.DEVNULL, env=env, creationflags=NOWIN)
            if p.poll() is not None or cs.split('Initial Catalog=')[0] != env['PPC_CONN'].split('Initial Catalog=')[0]:
                p.kill(), p.wait()               # ended, or made for another server / login
                p = None
        q = sql.encode('utf-8')
        try:
            p.stdin.write(f"{database or DATABASE}\t{len(q)}\n".encode() + q)
            p.stdin.flush()
            head = p.stdout.readline().decode().split('\t')
            text = p.stdout.read(int(head[1])).decode('utf-8', 'replace') if len(head) == 2 else None
        except (OSError, ValueError):
            text = None
        if text is None:                         # the helper ended
            p.kill(), p.wait()
            if p.returncode != 2:                # 2 = a helper without 'serve' (it ran nothing): use the one-query way below
                raise SqlError('the database helper stopped while running the query')
            _OLD_HELPER.append(1)
        else:
            _IDLE.put((cs, p))
            if head[0] != 'OK':
                raise SqlError(text.strip())
            return text
    r = subprocess.run([HELPER, 'query'], input=sql, capture_output=True, text=True, encoding='utf-8',
                       errors='replace', env=env, creationflags=NOWIN)
    if r.returncode != 0:
        raise SqlError((r.stdout + r.stderr).strip())
    return r.stdout


def lit(v):
    if v is None:
        return 'NULL'
    if isinstance(v, bool):
        return '1' if v else '0'
    if isinstance(v, (dt.date, dt.datetime)):
        return "'" + v.isoformat(sep=' ') + "'" if isinstance(v, dt.datetime) else "'" + v.isoformat() + "'"
    if isinstance(v, (int, float)):
        return repr(v)
    return "N'" + str(v).replace("'", "''") + "'"


def query(sql, database=DATABASE):
    """run SQL, return list of rows (lists of str) of the last result set"""
    if USE_HELPER:
        return [line.split('\t') for line in _helper('SET NOCOUNT ON; ' + sql, database).splitlines() if line.strip() != '']
    else:
        r = subprocess.run(['sqlcmd', '-S', SERVER, '-E', '-C', '-b', '-d', database, '-W', '-h', '-1', '-s', '\t',
                            '-Q', 'SET NOCOUNT ON; ' + sql], capture_output=True, text=True, encoding='utf-8', errors='replace', creationflags=NOWIN)
    if r.returncode != 0:
        raise SqlError((r.stdout + r.stderr).strip())
    rows = [line.split('\t') for line in r.stdout.splitlines() if line.strip() != '']
    # sqlcmd cuts NULL to the column width ('N', 'NU', 'NUL'): read such a result again with the exact (slower) client
    if not USE_HELPER and os.path.exists(HELPER) and any(c in ('N', 'NU', 'NUL') for x in rows for c in x):
        return query_secret(sql, database)
    return rows


def query_to_file(sql, path, fs='|~|', rs='|~~|\n', database=DATABASE):
    """big result straight into a text file (export); values keep their tabs / line breaks"""
    if USE_HELPER:
        r = subprocess.run([HELPER, 'query', '--out', path, '--fs', fs, '--rs', rs.replace('\n', '\\n')], input=sql,
                           capture_output=True, text=True, encoding='utf-8', errors='replace', env=_env(database), creationflags=NOWIN)
    else:
        r = subprocess.run(['bcp', sql, 'queryout', path, '-S', SERVER, '-T', '-u', '-c', '-C', '65001', '-t', fs,
                            '-r', rs.replace('\n', '\\n')], capture_output=True, text=True, errors='replace', creationflags=NOWIN)
    if r.returncode != 0 or not os.path.exists(path):
        raise SqlError(f'export failed: {(r.stdout + r.stderr)[-500:]}')


def run_file(path, database=DATABASE):
    if USE_HELPER:
        r = subprocess.run([HELPER, 'runfile', path], capture_output=True, text=True, encoding='utf-8', errors='replace',
                           env=_env(database), creationflags=NOWIN)
    else:
        r = subprocess.run(['sqlcmd', '-S', SERVER, '-E', '-C', '-b', '-d', database, '-i', path],
                           capture_output=True, text=True, encoding='utf-8', errors='replace', creationflags=NOWIN)
    if r.returncode != 0:
        raise SqlError((r.stdout + r.stderr).strip())
    return r.stdout


_cols_cache = {}


def columns(table, database=None):
    key = (database or DATABASE, table)
    if key not in _cols_cache:
        sch, name = table.split('.')
        rows = query(f"SELECT c.name FROM sys.columns c JOIN sys.tables t ON t.object_id=c.object_id "
                     f"WHERE SCHEMA_NAME(t.schema_id)='{sch}' AND t.name='{name}' AND c.is_identity=0 ORDER BY c.column_id", database=database or DATABASE)
        _cols_cache[key] = [r[0] for r in rows]
    return _cols_cache[key]


def _cell(v):
    if v is None:
        return ''
    if isinstance(v, bool):
        return '1' if v else '0'
    if isinstance(v, float):
        if v != v or v in (float('inf'), float('-inf')):
            return ''
        return repr(v)
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()
    return str(v).replace('\t', ' ').replace('\r', ' ').replace('\n', ' ')


def write_tsv(path, table, rows, database=None):
    cols = columns(table, database)
    with open(path, 'w', encoding='utf-8', newline='') as f:
        for r in rows:
            f.write('\t'.join(_cell(r.get(c)) for c in cols) + '\n')
    return len(rows)


def bcp_in(table, path, database=None):
    """bulk copy a TSV into table (of DATABASE, or another database on the same server); identity columns are excluded via a format file"""
    database = database or DATABASE
    cols = columns(table, database)
    if USE_HELPER:
        if os.path.exists(path + '.err'):
            os.remove(path + '.err')
        r = subprocess.run([HELPER, 'bulk', table, path, path + '.err'], capture_output=True, text=True, encoding='utf-8',
                           errors='replace', env=_env(database), creationflags=NOWIN)
        if r.returncode != 0:
            err = open(path + '.err', encoding='utf-8', errors='replace').read() if os.path.exists(path + '.err') else ''
            plain = explain_bcp(table, cols, err, r.stdout + r.stderr)
            raise SqlError(f'bulk load {table} failed: {plain}\n{r.stdout[-1500:]}\n{r.stderr[-800:]}\n{err[:1500]}')
        return r.stdout
    allcols = query(f"SELECT c.name, c.is_identity FROM sys.columns c JOIN sys.tables t ON t.object_id=c.object_id "
                    f"WHERE SCHEMA_NAME(t.schema_id)='{table.split('.')[0]}' AND t.name='{table.split('.')[1]}' ORDER BY c.column_id", database=database)
    fmt = path + '.fmt'
    lines = ['14.0', str(len(cols))]
    for i, c in enumerate(cols, 1):
        term = r'\n' if i == len(cols) else r'\t'
        server_col = [n for n, (name, _) in enumerate(allcols, 1) if name == c][0]
        # bcp maps by server column number; the name is only a label and the file must be ASCII
        label = c if c.isascii() and ' ' not in c else f'c{server_col}'
        lines.append(f'{i}\tSQLCHAR\t0\t0\t"{term}"\t{server_col}\t{label}\t""')
    with open(fmt, 'w', encoding='ascii') as f:
        f.write('\n'.join(lines) + '\n')
    r = subprocess.run(['bcp', f'{database}.{table}', 'in', path, '-S', SERVER, '-T', '-u', '-f', fmt, '-C', '65001',
                        '-k', '-b', '100000', '-m', '1', '-e', path + '.err'],
                       capture_output=True, text=True, encoding='utf-8', errors='replace', creationflags=NOWIN)
    if r.returncode != 0 or 'Error' in r.stdout:
        err = ''
        if os.path.exists(path + '.err'):
            err = open(path + '.err', encoding='utf-8', errors='replace').read()
        plain = explain_bcp(table, cols, err, r.stdout + r.stderr)
        raise SqlError(f'bcp {table} failed: {plain}\n{r.stdout[-1500:]}\n{r.stderr[-800:]}\n{err[:1500]}')
    return r.stdout


BCP_HINTS = {
    'invalid character value for cast': 'the value is not a valid number or date for this column',
    'right truncation': 'the text is longer than the column allows',
    'numeric value out of range': 'the number is too big for this column',
    'datetime field overflow': 'the date is outside the allowed range',
    'cannot insert the value null': 'the column needs a value but the cell is empty',
    'violation of primary key': 'the same row (key) appears twice in the file',
}


def explain_bcp(table, cols, err_text, out_text=''):
    """turn bcp's error file into plain words: which row / column / value broke the load (added 2026-11-10)"""
    import re as _re
    msgs = []
    lines = err_text.splitlines()
    for i, line in enumerate(lines):
        m = _re.match(r'#@ Row (\d+), Column (\d+): (.*?) @#', line)
        if not m:
            continue
        row, col, why = int(m.group(1)), int(m.group(2)), m.group(3)
        name = cols[col - 1] if 0 < col <= len(cols) else f'column {col}'
        data = lines[i + 1].split('\t') if i + 1 < len(lines) else []
        val = data[col - 1] if 0 < col <= len(data) else '?'
        hint = next((h for k, h in BCP_HINTS.items() if k in why.lower()), why)
        msgs.append(f"data row {row}, column '{name}', value '{val[:60]}': {hint}")
    if not msgs:
        low = out_text.lower()
        hint = next((h for k, h in BCP_HINTS.items() if k in low), '')
        return f'{hint} (no row detail from bcp)' if hint else 'see the bcp message below'
    more = f' (+{len(msgs) - 3} more)' if len(msgs) > 3 else ''
    return '; '.join(msgs[:3]) + more
