"""Full-detail 3D model from a Navisworks file -> PPC database (sitemon.Model3D), used by the Site Monitor's 3D page.

    1. compile the Navisworks plug-in (NwdExport.cs) and the runner (NwdRun.cs) with the .NET Framework compiler
    2. NwdRun opens the .nwd in Navisworks Manage (headless) and writes
         mesh.bin    EVERY triangle of every tagged equipment / foundation / structure / pipe object of ALL units, welded at 1 cm (= the 1 cm grid of the packed file), nothing dropped
         catalog.tsv every named object of the model (also those without geometry)
         meshx.bin   the rest: structural steel, civil, electrical, instruments, supports, untagged parts (e.g. the heater /H-5301/2/3)
    3. pack.py packs that into one file per unit (<unit>.bin) + model3d.bin (overview boxes) + model3d.json (tags, units)
    4. tools\\model3d.ps1 stores them in sitemon.Model3D / sitemon.Blob; the Site Monitor downloads a unit the first time it is opened.

run(nwd, say) is called by the importer (navis_ui.py); `python build_model3d.py <file.nwd>` does the same from a console.
Needs Navisworks Manage (any version: the newest under Program Files\\Autodesk) - about 1.5 hours for a 500 MB model.
"""
import glob, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
def find_navisworks():
    """the newest Navisworks Manage / Simulate on this PC (2026, 2027, ...), or ''"""
    got = glob.glob(os.path.join(os.environ.get('ProgramFiles', ''), 'Autodesk', 'Navisworks *', 'Autodesk.Navisworks.Automation.dll'))
    return os.path.dirname(max(got, key=lambda p: (os.path.basename(os.path.dirname(p))[-4:], p))) if got else ''


NAV = find_navisworks()
CSC = os.path.join(os.environ.get('WINDIR', ''), 'Microsoft.NET', 'Framework64', 'v4.0.30319', 'csc.exe')
NOWIN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def _run(cmd, say, tail=None, env=None):
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace', creationflags=NOWIN, env=env)
    last = ''
    for line in p.stdout:
        line = line.rstrip()
        if line:
            last = line
            say(line)
    rc = p.wait()
    if rc != 0:
        raise RuntimeError(f'{os.path.basename(cmd[0])} failed (exit {rc}): {last}')


def _extract(runner, nwd, plug, out, mode, say, units=None):
    """one Navisworks pass; raises unless the plug-in wrote its closing DONE line (NwdRun exits 0 even for a pass cut short)"""
    log = out + '.log'
    for f in (out, log):             # a log left by an earlier run must not vouch for this one
        if os.path.exists(f):
            os.remove(f)
    _run([runner, nwd, plug, out, mode] + ([','.join(units)] if units and mode != 'full' else []), say, env=dict(os.environ, NAVISWORKS_DIR=NAV))
    check_done(log)


def check_done(log):
    last = ''
    if os.path.exists(log):
        with open(log, encoding='utf-8-sig', errors='replace') as f:
            for line in f:
                last = line.strip() or last
    if not last.startswith('DONE '):
        raise RuntimeError(f'Navisworks extraction is incomplete ({os.path.basename(log)} has no closing DONE line) - '
                           'nothing was stored in the database. Run it again and leave the app open until it finishes.')


def tags_for_pack(work, say):
    """tags.json for pack.py: the database's tag names by unit, so 3D objects get the names the PMS uses (none = Navisworks names)"""
    import json
    out = {}
    try:
        from ppc import db
        for r in db.query("SELECT DISTINCT ISNULL(UnitCode, ''), Tag FROM rpt.DimActivity WHERE ISNULL(Tag, '') <> ''"):
            if len(r) == 2:
                out.setdefault(r[0], []).append(r[1])
    except Exception as e:
        say(f'     tag names from the database not read ({str(e)[:120]}) - the Navisworks names are used')
    json.dump(out, open(os.path.join(work, 'tags.json'), 'w', encoding='utf-8'))
    os.environ['NAV3D_DATA'] = work


def run(nwd, say=print, work=None, upload=True, units=None):
    """units: list of unit names ("52", "CIVIL_SITE") to keep; None = every unit. Detail is always the full 1 cm mesh."""
    if not NAV:
        raise RuntimeError('Navisworks Manage is not installed on this PC - the full-detail extraction needs it.')
    say(f'Navisworks: {NAV}')
    work = work or os.path.join(os.environ.get('PPC_DATA') or os.path.dirname(os.path.dirname(HERE)), 'nav3d_work')
    out = os.path.join(work, 'out')
    os.makedirs(out, exist_ok=True)
    api = [f'-r:{NAV}\\Autodesk.Navisworks.{n}.dll' for n in ('Api', 'ComApi', 'Interop.ComApi')]
    say('1/4  compiling the Navisworks plug-in ...')
    _run([CSC, '-nologo', '-target:library', f'-out:{work}\\NwdExport.dll'] + api + [os.path.join(HERE, 'NwdExport.cs')], say)
    _run([CSC, '-nologo', '-target:exe', f'-out:{work}\\NwdRun.exe', f'-r:{NAV}\\Autodesk.Navisworks.Automation.dll', os.path.join(HERE, 'NwdRun.cs')], say)
    catalog, mesh, meshx = os.path.join(work, 'catalog.tsv'), os.path.join(work, 'mesh.bin'), os.path.join(work, 'meshx.bin')
    plug, runner = os.path.join(work, 'NwdExport.dll'), os.path.join(work, 'NwdRun.exe')
    say('2/4  Navisworks: every triangle of all tagged equipment, foundations, structures and pipes - ALL units (about 2 hours for a 500 MB model; the PC stays usable) ...')
    if units:
        say('     units: ' + ', '.join(units))
    _extract(runner, nwd, plug, mesh, 'mesh', say, units)
    say('2/4  Navisworks: structural steel, civil, electrical, instruments, supports and untagged parts - ALL units (about 1 hour) ...')
    _extract(runner, nwd, plug, meshx, 'meshextra', say, units)
    say('2/4  Navisworks: the tag catalogue (every named object, also those without geometry) ...')
    _extract(runner, nwd, plug, catalog, 'full', say)
    say('3/4  packing one file per unit ...')
    tags_for_pack(work, say)
    for f in glob.glob(os.path.join(out, '*')):
        os.remove(f)
    _run([sys.executable.replace('pythonw.exe', 'python.exe'), '-I', '-u', os.path.join(HERE, 'pack.py'), mesh + ';' + meshx, catalog, out, os.path.join(work, 'tmp'), ','.join(units or [])], say)
    if not [f for f in os.listdir(out) if f.endswith('.bin') and f != 'model3d.bin']:
        raise RuntimeError('No 3D shapes were found for the chosen units - nothing was stored (the 3D map in the database is unchanged).')
    if upload:
        say('4/4  storing in the database (replaces the whole 3D map: units not in this run are removed) ...')
        ps1 = os.path.join(os.path.dirname(HERE), 'tools', 'model3d.ps1')
        from ppc import db
        _run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ps1, 'upload', '-From', out, '-Replace',
              '-Server', db.SERVER, '-Database', db.DATABASE], say)
    say('Done - the Site Monitor shows the new detail the next time a unit is opened.')
    return out


if __name__ == '__main__':
    run(sys.argv[1])
