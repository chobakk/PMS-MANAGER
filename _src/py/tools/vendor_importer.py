r"""Copies the PMS MANAGER Importer (D:\CLAUDE\PPC-SQL) into apps\importer\core and applies the few patches that let it run inside the
universal window. Re-run it whenever the importer changes; the patches are text replacements that FAIL LOUDLY when the source moved."""
import os, shutil, sys

SRC = r'D:\CLAUDE\PPC-SQL'
DST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'apps', 'importer', 'core')
SKIP_DIRS = {'loads', 'tests', '__pycache__', 'logship'}
SKIP_FILES = {'build_exe.py', 'app_update.py', 'access_manager.pyw', 'appsource.ps1', 'make_icon.ps1', 'owner_launcher.cs', 'move_db_to_d.py'}
KEEP_TOP = ('powerbi', 'weekly_neo', 'weekly_cycle', 'nav3d', 'reports', 'sql', 'plugins', 'ppc', 'assets', 'tools')
if os.path.isdir(DST):
    shutil.rmtree(DST)
for root, dirs, files in os.walk(SRC):
    dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith('.')]
    rel = os.path.relpath(root, SRC)
    if rel != '.' and rel.split(os.sep)[0] not in KEEP_TOP:
        continue
    for f in files:
        keep = rel in (os.path.join('weekly_cycle', 'template'), os.path.join('weekly_neo', 'template'))   # both weekly templates travel with the app
        if f in SKIP_FILES or (not keep and f.endswith(('.pyc', '.cmd', '.pbix', '.pbit', '.xlsx', '.xlsm', '.zip', '.md'))):
            continue
        if rel == '.' and not f.endswith(('.py', '.pyw', '.json', '.png', '.ico')):
            continue
        os.makedirs(os.path.join(DST, rel), exist_ok=True)
        shutil.copy2(os.path.join(root, f), os.path.join(DST, rel, f))
os.rename(os.path.join(DST, 'importer_app.pyw'), os.path.join(DST, 'importer_core.py'))


def patch(path, pairs):
    s = open(path, encoding='utf-8').read()
    for old, new in pairs:
        if old not in s:
            sys.exit('PATCH FAILED (importer source changed): %r in %s' % (old[:70], os.path.basename(path)))
        s = s.replace(old, new, 1)
    open(path, 'w', encoding='utf-8').write(s)


PYW = "sys.executable.replace('python.exe', 'pythonw.exe')"
patch(os.path.join(DST, 'importer_core.py'), [
    ("class App(tk.Tk):", "from embed import EmbedRoot\n\n\nclass App(EmbedRoot):"),
    (r"TMPDIR = r'D:\CLAUDE\_tmp' if os.path.isdir(r'D:\CLAUDE') else os.path.join(HERE, 'loads', 'tmp')",
     "TMPDIR = os.path.join(os.environ.get('PPC_DATA') or os.path.join(HERE, 'loads'), 'tmp')      # universal build: per-PC data folder"),
    # the four "restart the app" sites start the whole universal exe again (the loaders read the phase / connection at import time)
    ("subprocess.Popen([%s, os.path.abspath(__file__)], cwd=HERE, env=env,\n                         creationflags=NOWIN)\n        self.destroy()" % PYW, "self.relaunch(env)"),
    ("subprocess.Popen([%s, os.path.abspath(__file__)], cwd=HERE, creationflags=NOWIN)\n        self.destroy()" % PYW, "self.relaunch()"),
    ("subprocess.Popen([%s, os.path.abspath(__file__)], cwd=HERE, creationflags=NOWIN)\n            self.destroy()" % PYW, "self.relaunch()"),
    ("subprocess.Popen([%s, '-I', os.path.abspath(__file__)], cwd=HERE, creationflags=NOWIN)\n        self.app.destroy()" % PYW, "self.app.relaunch()"),
])
print('vendored importer ->', DST, sum(len(f) for _, _, f in os.walk(DST)), 'files')

# dark theme colours of the importer -> the universal navy palette; status colours readable on dark
for fn in ('importer_core.py', 'ui_look.py'):
    pth = os.path.join(DST, fn)
    s = open(pth, encoding='utf-8').read()
    for a, b in (('#1f2428', '#0f1c30'), ('#2a3036', '#15253f'), ('#3a4148', '#28426a'), ('#38404a', '#1f3a60'), ('#6cb6d9', '#4aa3ff')):
        s = s.replace(a, b)
    if fn == 'importer_core.py':
        old = "TEAL, ORANGE, GREEN, RED, AMBER = '#1f6f8b', '#e8542b', '#0a7a0a', '#c00000', '#a05a00'"
        assert old in s, 'status colours moved'
        s = s.replace(old, "TEAL, ORANGE, GREEN, RED, AMBER = '#1f6f8b', '#e8542b', '#22a559', '#e5484d', '#e09f00'")
    open(pth, 'w', encoding='utf-8').write(s)
print('palette patched')
