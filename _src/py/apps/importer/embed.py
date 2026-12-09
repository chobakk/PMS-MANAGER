"""Lets the PMS MANAGER Importer's App (written as a main window, class App(tk.Tk)) live inside a frame of the universal window."""
import tkinter as tk
from tkinter import ttk


class EmbedRoot(tk.Frame):
    parent = None            # set by create() just before App() is built

    def __init__(self, *a, **k):
        super().__init__(EmbedRoot.parent)
        self._top = self.winfo_toplevel()
        self._menu = ''
        self._close_cb = None
        self._theme = ttk.Style(self).theme_use()      # the importer switches the ttk theme: put the shell's back on close

    # --- window-level calls of a main window: the shell owns the window, so they do nothing (or go to the shell) ---
    def title(self, *a): return ''
    def geometry(self, *a): return '1280x800+0+0'
    def minsize(self, *a): pass
    def maxsize(self, *a): pass
    def resizable(self, *a): pass
    def state(self, *a): return 'normal'
    def withdraw(self): pass
    def deiconify(self): pass
    def iconbitmap(self, *a, **k): pass
    def iconphoto(self, *a, **k): pass
    def attributes(self, *a, **k): return ''
    def overrideredirect(self, *a): pass
    def mainloop(self, *a): pass
    def quit(self): pass

    def protocol(self, name=None, func=None):
        if name == 'WM_DELETE_WINDOW':
            self._close_cb = func
        return ''

    def config(self, cnf=None, **kw):
        if 'menu' in kw:
            self._menu = kw.pop('menu')
            self._top.config(menu=self._menu)       # the menu bar of the shell window while this app is on screen
        if cnf or kw:
            return super().config(cnf or {}, **kw)
    configure = config

    def cget(self, key):
        return self._menu if key == 'menu' else super().cget(key)

    def destroy(self):
        if self._menu:
            try:
                self._top.config(menu='')
            except tk.TclError:
                pass
        try:
            ttk.Style(self._top).theme_use(self._theme)
        except tk.TclError:
            pass
        super().destroy()

    # --- the shell's hooks ---
    def can_close(self):
        from tkinter import messagebox
        if getattr(self, 'running', False):
            return messagebox.askyesno('Import running', 'An import is still running. Leave anyway?\n(the file being loaded now is finished by its own program)', parent=self)
        return True

    def close(self):
        try:
            self.store_settings()
        except Exception:
            pass

    def relaunch(self, env=None):
        """the importer asks for a restart (phase / look / connection): start the whole universal exe again and leave"""
        import os, threading
        threading.Timer(0.4, lambda: os._exit(3)).start()
        return
        import subprocess, sys
        from univ import config
        cmd = [config.EXE] if config.FROZEN else [sys.executable, os.path.join(config.BASE, 'main.py')]
        subprocess.Popen(cmd, env=dict(os.environ, **(env or {})), close_fds=True)
        threading.Timer(0.4, lambda: os._exit(0)).start()
