"""Paths, version, and the embedded database logins (one least-privilege SQL login per app, same as the old exes)."""
import base64, json, os, sys

VERSION = '1.0.0'
APP_KEY = 'universal'            # release line in sitemon.AppRelease
APP_NAME = 'PMS MANAGER'
DEV = ('Mostafa Davoodi', 'chobakk72@gmail.com', '+989035585175')
FROZEN = getattr(sys, 'frozen', False)
BASE = getattr(sys, '_MEIPASS', None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # code + assets
EXE = sys.executable if FROZEN else os.path.abspath(sys.argv[0])
DATA = os.environ.get('UNIV_DATA') or os.path.join(os.environ.get('LOCALAPPDATA') or os.path.expanduser('~'), 'PMS MANAGER')
os.makedirs(DATA, exist_ok=True)
SERVERS = [r'.\DATABASE_POWERBI', r'127.0.0.1\DATABASE_POWERBI', '.,15000', '127.0.0.1,15000']
_KEY = b'SolehIran-PMS-Manager-U'


def asset(name):
    return os.path.join(BASE, 'assets', name)


def _xor(b):
    return bytes(c ^ _KEY[i % len(_KEY)] for i, c in enumerate(b))


def pack_logins(logins):
    """build step: {"monitor": {"database", "user", "password"}, ...} -> obfuscated bytes for univ/conn.dat (not encryption)"""
    return base64.b64encode(_xor(json.dumps(logins).encode()))


def logins():
    """app key -> {database, user, password}. Frozen exe: from conn.dat; dev: conn.dat if built, else the apps' CONNECTION.txt"""
    p = os.path.join(BASE, 'univ', 'conn.dat')
    if os.path.exists(p):
        return json.loads(_xor(base64.b64decode(open(p, 'rb').read())))
    out = {}
    for key, folder in (('monitor', 'PPC-Viewer'), ('pmsdesk', 'PMS-Desk'), ('manager', 'Access-Manager')):
        f = os.path.join(r'D:\CLAUDE', folder, 'CONNECTION.txt')
        if os.path.exists(f):
            kv = dict(l.strip().split('=', 1) for l in open(f, encoding='utf-8-sig') if '=' in l)
            out[key] = {'database': kv.get('database', 'PPC_Soleh'), 'user': kv['user'], 'password': kv['password']}
    return out
