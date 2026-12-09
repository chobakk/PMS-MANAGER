"""The PPC Importer as a plain window ("PPC Importer"), started by the ARUP Universal host exe, which docks the window into its own frame.
Who is signed in comes from the host (UNIV_USER / UNIV_DISPLAY / UNIV_ROLE) - the host already checked the account."""
import os, sys
import tkinter as tk
from univ import config


class Ctx:
    data_dir = config.DATA
    user = os.environ.get('UNIV_USER', '')
    display = os.environ.get('UNIV_DISPLAY', '') or user
    role = os.environ.get('UNIV_ROLE', '')
    apps = ['importer']
    pms_role = None
    back = staticmethod(lambda: None)
    log = staticmethod(lambda *a, **k: None)


def run():
    root = tk.Tk()
    root.title('PPC Importer')
    root.geometry('1280x800+-32000+-32000')      # off-screen until PMS MANAGER docks it, so no window flashes up first
    try:
        root.iconbitmap(config.asset('odcc.ico'))
    except tk.TclError:
        pass
    import apps.importer as imp
    w = imp.create(root, Ctx())
    w.pack(fill='both', expand=True)
    root.mainloop()
