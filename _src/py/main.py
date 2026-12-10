"""Entry of bin\\PMS Importer.exe: the PMS MANAGER Importer window (docked by PMS MANAGER.exe), or - for the loaders it starts - a Python interpreter."""
import os, runpy, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def python_mode():
    """the importer starts its loaders as  <python> -I -X utf8 -u script.py args ; in the single exe 'python' is the exe itself"""
    a = sys.argv[1:]
    i = 0
    while i < len(a) and a[i].startswith('-'):
        i += 2 if a[i] == '-X' else 1
    script, rest = a[i], a[i + 1:]
    sys.argv = [script] + rest
    # the frozen exe ignores -X utf8, so output would use the PC's ANSI code page (cp1256 can't print Persian letters like U+06CC)
    for s in (sys.stdout, sys.stderr):
        if s: s.reconfigure(encoding='utf-8', errors='replace')
    sys.path.insert(0, os.path.dirname(script))
    runpy.run_path(script, run_name='__main__')


if __name__ == '__main__':
    if '--importer-window' in sys.argv and os.environ.get('PPC_DB'):
        import importer_window
        importer_window.run()
    elif getattr(sys, 'frozen', False) and len(sys.argv) > 2 and sys.argv[1] == '-I':
        python_mode()
    else:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, 'Please start PMS MANAGER.exe.', 'PMS MANAGER', 0x40)
