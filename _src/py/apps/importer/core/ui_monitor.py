"""The look of PMS MANAGER Site Monitor for the Tk apps (2026-11-25): a left navigation panel with the logo, small group
headings, a teal marker on the open page and the signed-in person at the bottom.

    install(win, nb, title, subtitle, group_of, dark=False)
        win       the main window            nb        its ttk.Notebook (its own tab strip is hidden; the pages stay)
        group_of  function(tab text) -> heading text (tabs of the same heading are listed together)
Works for the PMS MANAGER Importer and the Access Manager (same module, same look).
"""
import os
import tkinter as tk
from tkinter import ttk

HERE = os.path.dirname(os.path.abspath(__file__))
TEAL = '#2bb3a3'

LIGHT = dict(bg='#fbfcfd', fg='#3b4a5a', hi='#0f1d2e', mut='#8a98a8', line='#e3e9ef', on='#e1f4f1', hov='#eef5f6', card='#ffffff')
DARK = dict(bg='#07101f', fg='#b9c6d8', hi='#ffffff', mut='#5f7593', line='#16263f', on='#10343a', hov='#0d1a30', card='#ffffff')


def _png(name, sub=1):
    try:
        im = tk.PhotoImage(file=os.path.join(HERE, 'assets', name))
        return im.subsample(sub) if sub > 1 else im
    except Exception:
        return None


def scale_of(w):
    try:
        return max(1.0, w.winfo_fpixels('1i') / 96.0)
    except Exception:
        return 1.0


class Sidebar(tk.Frame):
    def __init__(self, win, nb, title, subtitle, group_of, dark=False, user_line=''):
        self.C = DARK if dark else LIGHT
        C = self.C
        k = scale_of(win)
        tk.Frame.__init__(self, win, bg=C['bg'], width=int(232 * k))
        self.pack_propagate(False)
        self.nb, self.group_of, self.k = nb, group_of, k
        self.items = {}                                  # tab id -> (row, bar, label widgets)
        # brand
        br = tk.Frame(self, bg=C['bg'])
        br.pack(fill='x', padx=int(14 * k), pady=(int(16 * k), int(12 * k)))
        self.logo = _png('icon_48.png')
        if self.logo:
            lw = tk.Label(br, image=self.logo, bg='#ffffff', bd=0, padx=3, pady=3, highlightthickness=1, highlightbackground=C['line'])
            lw.pack(side='left')
        tb = tk.Frame(br, bg=C['bg'])
        tb.pack(side='left', padx=10)
        tk.Label(tb, text=title, bg=C['bg'], fg=C['hi'], font=('Segoe UI', 11, 'bold'), anchor='w').pack(anchor='w')
        tk.Label(tb, text=subtitle, bg=C['bg'], fg=C['mut'], font=('Segoe UI', 8), anchor='w').pack(anchor='w')
        tk.Frame(self, bg=C['line'], height=1).pack(fill='x')
        # pages
        self.nav = tk.Frame(self, bg=C['bg'])
        self.nav.pack(fill='both', expand=True, padx=int(8 * k), pady=int(6 * k))
        self.build()
        # footer: who is signed in
        tk.Frame(self, bg=C['line'], height=1).pack(fill='x', side='bottom')
        ft = tk.Frame(self, bg=C['bg'])
        ft.pack(fill='x', side='bottom', padx=int(14 * k), pady=int(10 * k))
        self.dot = tk.Label(ft, text='●', fg='#3ccf7d', bg=C['bg'], font=('Segoe UI', 9))
        self.dot.pack(side='left')
        self.who = tk.Label(ft, text=user_line, bg=C['bg'], fg=C['mut'], font=('Segoe UI', 8), anchor='w', justify='left', wraplength=int(190 * k))
        self.who.pack(side='left', padx=6)
        nb.bind('<<NotebookTabChanged>>', self.mark, add='+')
        self.after(80, self.mark)

    def build(self):
        C, k = self.C, self.k
        groups = {}                      # heading -> its tabs (headings in the order they first appear)
        for t in self.nb.tabs():
            if self.nb.tab(t, 'state') == 'hidden':
                continue
            text = self.nb.tab(t, 'text').strip()
            groups.setdefault(self.group_of(text), []).append((t, text))
        order = [(g, t, text) for g, lst in groups.items() for t, text in lst]
        last = None
        for g, t, text in order:
            if g != last:
                last = g
                tk.Label(self.nav, text=g.upper(), bg=C['bg'], fg=C['mut'], font=('Segoe UI', 7, 'bold'), anchor='w').pack(
                    fill='x', padx=int(10 * k), pady=(int(10 * k), int(2 * k)))
            row = tk.Frame(self.nav, bg=C['bg'], cursor='hand2')
            row.pack(fill='x', pady=1)
            bar = tk.Frame(row, bg=C['bg'], width=3)
            bar.pack(side='left', fill='y')
            icon, _, name = text.partition(' ')
            if not name:
                icon, name = '', text
            ic = tk.Label(row, text=icon, bg=C['bg'], fg=C['fg'], font=('Segoe UI Emoji', 11), width=3)
            ic.pack(side='left', pady=int(4 * k))
            nm = tk.Label(row, text=name, bg=C['bg'], fg=C['fg'], font=('Segoe UI', 10), anchor='w')
            nm.pack(side='left', fill='x', expand=True, pady=int(4 * k))
            for w in (row, bar, ic, nm):
                w.bind('<Button-1>', lambda e, t=t: self.go(t))
                w.bind('<Enter>', lambda e, t=t: self.hover(t, True))
                w.bind('<Leave>', lambda e, t=t: self.hover(t, False))
            self.items[str(t)] = (row, bar, ic, nm)

    def go(self, t):
        try:
            self.nb.select(t)
        except Exception:
            pass

    def paint(self, t, bg, on):
        C = self.C
        row, bar, ic, nm = self.items[t]
        for w in (row, ic, nm):
            w.configure(bg=bg)
        bar.configure(bg=TEAL if on else bg)
        nm.configure(fg=C['hi'] if on else C['fg'], font=('Segoe UI', 10, 'bold' if on else 'normal'))
        ic.configure(fg=C['hi'] if on else C['fg'])

    def hover(self, t, inside):
        if t not in self.items or t == str(self.nb.select()):
            return
        self.paint(t, self.C['hov'] if inside else self.C['bg'], False)

    def mark(self, e=None):
        cur = str(self.nb.select())
        for t in self.items:
            self.paint(t, self.C['on'] if t == cur else self.C['bg'], t == cur)


def install(win, nb, title, subtitle, group_of, dark=False, user_line=''):
    """hide the notebook's own tab strip and put the Site-Monitor-style panel to its left"""
    st = ttk.Style(win)
    try:
        st.layout('Hidden.TNotebook.Tab', [])
        st.configure('Hidden.TNotebook', tabmargins=0, borderwidth=0)
        nb.configure(style='Hidden.TNotebook')
    except Exception:
        pass
    sb = Sidebar(win, nb, title, subtitle, group_of, dark, user_line)
    sb.pack(side='left', fill='y', before=nb)
    win.sidebar = sb
    return sb


# ------------------------------------------------------------------ one look for every window (2026-11-25)
PAL_LIGHT = dict(bg='#f3f6f9', bg2='#e9eef3', panel='#ffffff', panel2='#f7f9fb', line='#dfe5eb', fg='#1d2733', fg2='#4b5a6a',
                 mut='#8693a1', acc='#16897c', acc2='#2bb3a3', accL='#d9f1ee', org='#e8642b')
PAL_DARK = dict(bg='#0a1424', bg2='#0e1a2e', panel='#111f36', panel2='#15253f', line='#22355a', fg='#e6edf5', fg2='#aebbd0',
                mut='#7487a3', acc='#2bb3a3', acc2='#4fd1c1', accL='#123a3c', org='#f08a5d')


def apply_style(root, dark=False):
    """ttk + tk defaults in the colours and shapes of PMS MANAGER Site Monitor: every pop-up, table, button, field and tab of an
    app that calls this looks the same.  Call once after the window exists (and again after a theme change)."""
    P = PAL_DARK if dark else PAL_LIGHT
    s = ttk.Style(root)
    try:
        s.theme_use('clam')
    except Exception:
        pass
    F = ('Segoe UI', 9)
    s.configure('.', background=P['bg'], foreground=P['fg'], fieldbackground=P['panel'], bordercolor=P['line'], lightcolor=P['panel'],
                darkcolor=P['line'], troughcolor=P['bg2'], focuscolor=P['acc'], selectbackground=P['acc'], selectforeground='#ffffff',
                insertcolor=P['fg'], font=F)
    s.configure('TFrame', background=P['bg'])
    s.configure('TLabel', background=P['bg'], foreground=P['fg'])
    s.configure('TButton', background=P['panel'], foreground=P['fg'], bordercolor=P['line'], lightcolor=P['panel'], darkcolor=P['panel'],
                padding=(11, 5), relief='flat', focusthickness=0)
    s.map('TButton', background=[('disabled', P['bg']), ('pressed', P['accL']), ('active', P['accL'])],
          foreground=[('disabled', P['mut']), ('active', P['acc'])], bordercolor=[('active', P['acc']), ('focus', P['acc'])])
    s.configure('Big.TButton', background=P['acc'], foreground='#ffffff', bordercolor=P['acc'], lightcolor=P['acc'], darkcolor=P['acc'],
                font=('Segoe UI', 10, 'bold'), padding=(16, 8))
    s.map('Big.TButton', background=[('disabled', P['line']), ('pressed', P['acc2']), ('active', P['acc2'])],
          foreground=[('disabled', P['mut']), ('active', '#ffffff')], bordercolor=[('active', P['acc2'])])
    for w in ('TEntry', 'TCombobox', 'TSpinbox'):
        s.configure(w, fieldbackground=P['panel'], foreground=P['fg'], bordercolor=P['line'], lightcolor=P['panel'], darkcolor=P['panel'],
                    padding=4, insertcolor=P['fg'])
        s.map(w, bordercolor=[('focus', P['acc'])], lightcolor=[('focus', P['acc'])], fieldbackground=[('readonly', P['panel'])])
    s.configure('TCombobox', arrowcolor=P['fg2'], background=P['panel'])
    s.map('TCombobox', selectbackground=[('readonly', P['panel'])], selectforeground=[('readonly', P['fg'])])
    s.configure('Treeview', background=P['panel'], fieldbackground=P['panel'], foreground=P['fg'], bordercolor=P['line'], rowheight=24,
                lightcolor=P['panel'], darkcolor=P['panel'])
    s.map('Treeview', background=[('selected', P['acc'])], foreground=[('selected', '#ffffff')])
    s.configure('Treeview.Heading', background=P['panel2'], foreground=P['fg2'], font=('Segoe UI', 9, 'bold'), relief='flat',
                bordercolor=P['line'], padding=(6, 5))
    s.map('Treeview.Heading', background=[('active', P['accL'])], foreground=[('active', P['acc'])])
    s.configure('TNotebook', background=P['bg'], bordercolor=P['line'], tabmargins=(0, 0, 0, 0), borderwidth=0)
    s.configure('TNotebook.Tab', background=P['bg2'], foreground=P['fg2'], padding=(13, 6), bordercolor=P['line'], font=F)
    s.map('TNotebook.Tab', background=[('selected', P['panel']), ('active', P['accL'])],
          foreground=[('selected', P['acc']), ('active', P['acc'])])
    s.configure('TLabelframe', background=P['bg'], bordercolor=P['line'], lightcolor=P['bg'], darkcolor=P['bg'])
    s.configure('TLabelframe.Label', background=P['bg'], foreground=P['acc'], font=('Segoe UI', 9, 'bold'))
    s.configure('Card.TLabelframe', background=P['bg'], bordercolor=P['line'])
    s.configure('Card.TLabelframe.Label', background=P['bg'], foreground=P['acc'], font=('Segoe UI', 10, 'bold'))
    for w in ('TCheckbutton', 'TRadiobutton'):
        s.configure(w, background=P['bg'], foreground=P['fg'], indicatorbackground=P['panel'], indicatorforeground=P['acc'],
                    bordercolor=P['line'], focuscolor=P['bg'])
        s.map(w, background=[('active', P['bg'])], indicatorbackground=[('selected', P['panel']), ('pressed', P['accL'])],
              indicatorforeground=[('selected', P['acc'])], foreground=[('disabled', P['mut'])])
    s.configure('TScrollbar', background=P['line'], troughcolor=P['bg'], bordercolor=P['bg'], arrowcolor=P['mut'], gripcount=0,
                lightcolor=P['line'], darkcolor=P['line'], relief='flat')
    s.map('TScrollbar', background=[('active', P['mut'])])
    s.configure('TProgressbar', background=P['acc2'], troughcolor=P['line'], bordercolor=P['line'], lightcolor=P['acc2'], darkcolor=P['acc2'])
    s.configure('TSeparator', background=P['line'])
    s.layout('Hidden.TNotebook.Tab', [])      # the side panel replaces the tab strip of the main notebook (a theme switch resets it)
    s.configure('Hidden.TNotebook', tabmargins=0, borderwidth=0, background=P['bg'])
    s.configure('TPanedwindow', background=P['bg'])
    s.configure('Sash', background=P['line'])
    # plain Tk widgets made later (pop-ups, text boxes, lists)
    root.configure(bg=P['bg'])
    for pat, val in (('*Toplevel.background', P['bg']), ('*Text.background', P['panel']), ('*Text.foreground', P['fg']),
                     ('*Text.relief', 'flat'), ('*Text.highlightThickness', 1), ('*Text.highlightBackground', P['line']),
                     ('*Text.highlightColor', P['acc']), ('*Text.selectBackground', P['acc']), ('*Text.selectForeground', '#ffffff'),
                     ('*Listbox.background', P['panel']), ('*Listbox.foreground', P['fg']), ('*Listbox.relief', 'flat'),
                     ('*Listbox.highlightThickness', 1), ('*Listbox.highlightBackground', P['line']), ('*Listbox.selectBackground', P['acc']),
                     ('*Listbox.selectForeground', '#ffffff'), ('*Menu.font', ('Segoe UI', 9))):
        root.option_add(pat, val)
    return P
