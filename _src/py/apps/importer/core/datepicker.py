"""
Date range picker in the user's design (2026-11-13): presets on the left, calendar on the right, accents in the app colours.

    DateRangePicker(parent, start, end, on_apply, range_mode=True, min_max=lambda: (min_date, max_date),
                    data_days=lambda: set_of_dates)

Left: Date Range switch (off = one date), Today, Yesterday, Min Date, Max Date, Max Week, Max Month,
      "[n] days up to today", "[n] days starting today".
Right: Today / Clear / Apply, the two date boxes (MM/DD/YYYY, also accepts 2026-11-06 or Persian 1405.08.15),
      month + year pickers with < >, the calendar (weekends coloured, range as a band, ends as filled circles,
      today as a ring, a small dot under every day that has data in the database).
"""
import calendar
import datetime as dt
import tkinter as tk
from tkinter import ttk

# colours follow the app (teal / orange, light or dark theme); use_theme() is called by open_picker
THEMES = {
    'light': dict(ACC='#1f6f8b', ACC_FG='#ffffff', ACC_L='#d9ecf3', ACC_T='#e8542b', BG='#ffffff', SIDE='#f3f6f8',
                  TXT='#222222', MUTED='#8a949c', LINE='#c9d3da', DOT='#e8542b', OFF='#c9d3da'),
    'dark': dict(ACC='#1f6f8b', ACC_FG='#ffffff', ACC_L='#24414d', ACC_T='#f08a5d', BG='#1f2428', SIDE='#2a3036',
                 TXT='#e6e6e6', MUTED='#9aa4ad', LINE='#3a4148', DOT='#f08a5d', OFF='#4a525a'),
}


def use_theme(name='light'):
    globals().update(THEMES.get(name, THEMES['light']))


use_theme('light')
MONTHS = list(calendar.month_name)[1:]


def _jalali(d):
    try:
        from ppc.dates import gregorian_to_jalali
        y, m, dd = gregorian_to_jalali(d)
        return f'{y}.{m:02d}.{dd:02d}'
    except Exception:
        return ''


def _parse(s):
    s = (s or '').strip()
    if not s:
        return None
    for fmt in ('%m/%d/%Y', '%Y-%m-%d', '%Y/%m/%d', '%Y.%m.%d'):
        try:
            d = dt.datetime.strptime(s, fmt).date()
            if d.year < 1700:
                raise ValueError
            return d
        except ValueError:
            pass
    try:                     # Persian date
        import re
        from ppc.dates import jalali_to_gregorian
        m = re.fullmatch(r'(\d{4})[-./](\d{1,2})[-./](\d{1,2})', s)
        if m and int(m.group(1)) < 1700:
            return jalali_to_gregorian(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except Exception:
        pass
    return None


class Toggle(tk.Canvas):
    """small on/off switch like in the design"""
    def __init__(self, parent, var, command=None, bg=None):
        super().__init__(parent, width=34, height=18, bg=bg or SIDE, highlightthickness=0, cursor='hand2')
        self.var, self.command = var, command
        self.bind('<Button-1>', self.flip)
        self.draw()

    def draw(self):
        self.delete('all')
        on = self.var.get()
        self.create_oval(1, 1, 17, 17, fill=ACC if on else OFF, outline='')
        self.create_oval(17, 1, 33, 17, fill=ACC if on else OFF, outline='')
        self.create_rectangle(9, 1, 25, 17, fill=ACC if on else OFF, outline='')
        x = 25 if on else 9
        self.create_oval(x - 8, 1, x + 8, 17, fill='white', outline=LINE)

    def flip(self, e=None):
        self.var.set(not self.var.get())
        self.draw()
        if self.command:
            self.command()


class DateRangePicker(tk.Toplevel):
    CW, CH = 44, 34            # calendar cell size

    def __init__(self, parent, start=None, end=None, on_apply=None, range_mode=True,
                 min_max=None, data_days=None, title='Pick dates'):
        super().__init__(parent)
        self.title(title)
        self.configure(bg=BG)
        self.resizable(False, False)
        self.transient(parent)
        self.on_apply, self.min_max, self.data_days_fn = on_apply, min_max, data_days
        self.today = dt.date.today()
        self.start, self.end = start, (end if range_mode else start)
        self.v_range = tk.BooleanVar(value=range_mode)
        self.preset = None
        self.view = (self.start or self.today).replace(day=1)
        self.data_days = set()
        self._mm = None
        self.build()
        self.after(50, self._load_data_days)
        self.redraw()
        self.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_height()) // 3
        self.geometry(f'+{max(0, x)}+{max(0, y)}')
        try:
            self.grab_set()
        except tk.TclError:
            pass
        self.bind('<Escape>', lambda e: self.destroy())

    # ---------------------------------------------------------------- layout
    def build(self):
        side = tk.Frame(self, bg=SIDE, padx=14, pady=16)
        side.pack(side='left', fill='y')
        main = tk.Frame(self, bg=BG, padx=18, pady=14)
        main.pack(side='left', fill='both')

        r = tk.Frame(side, bg=SIDE)
        r.pack(anchor='w', pady=(0, 10))
        self.tog = Toggle(r, self.v_range, self.range_changed)
        self.tog.pack(side='left')
        tk.Label(r, text='  Date Range', bg=SIDE, fg=TXT, font=('Segoe UI', 9, 'bold')).pack(side='left')
        self.preset_lbls = {}
        for key in ('Today', 'Yesterday', 'Min Date', 'Max Date', 'Max Week', 'Max Month'):
            lb = tk.Label(side, text=key, bg=SIDE, fg=TXT, font=('Segoe UI', 9), padx=10, pady=4, cursor='hand2', anchor='w')
            lb.pack(anchor='w', fill='x', pady=2)
            lb.bind('<Button-1>', lambda e, k=key: self.pick_preset(k))
            self.preset_lbls[key] = lb
        tk.Frame(side, bg=SIDE, height=10).pack()
        self.v_up, self.v_from = tk.StringVar(), tk.StringVar()
        for var, text, kind in ((self.v_up, 'days up to today', 'up'), (self.v_from, 'days starting today', 'from')):
            f = tk.Frame(side, bg=SIDE)
            f.pack(anchor='w', pady=4)
            e = tk.Entry(f, textvariable=var, width=4, justify='center', relief='flat', bd=0, font=('Segoe UI', 9), bg=BG, fg=TXT, insertbackground=TXT,
                         highlightthickness=1, highlightbackground=LINE, highlightcolor=ACC)
            e.insert(0, '-')
            e.pack(side='left')
            e.bind('<FocusIn>', lambda ev, w=e: w.select_range(0, 'end'))
            e.bind('<Return>', lambda ev, k=kind, v=var: self.days_preset(k, v))
            e.bind('<FocusOut>', lambda ev, k=kind, v=var: self.days_preset(k, v))
            tk.Label(f, text='  ' + text, bg=SIDE, fg=TXT, font=('Segoe UI', 9)).pack(side='left')

        top = tk.Frame(main, bg=BG)
        top.pack(fill='x')
        b_today = tk.Label(top, text='Today', bg=ACC_L, fg=ACC_T, font=('Segoe UI', 9), padx=12, pady=5, cursor='hand2')
        b_today.pack(side='left')
        b_today.bind('<Button-1>', lambda e: self.pick_preset('Today'))
        b_apply = tk.Label(top, text='Apply', bg=ACC, fg=ACC_FG, font=('Segoe UI', 9, 'bold'), padx=14, pady=5, cursor='hand2')
        b_apply.pack(side='right')
        b_apply.bind('<Button-1>', lambda e: self.apply())
        b_clear = tk.Label(top, text='Clear', bg=BG, fg=TXT, font=('Segoe UI', 9), padx=12, pady=4, cursor='hand2',
                           highlightbackground=LINE, highlightthickness=1)
        b_clear.pack(side='right', padx=8)
        b_clear.bind('<Button-1>', lambda e: self.clear())

        boxes = tk.Frame(main, bg=BG)
        boxes.pack(fill='x', pady=(12, 2))
        self.v_s, self.v_e = tk.StringVar(), tk.StringVar()
        self.box_s = self._date_box(boxes, self.v_s, 'start')
        self.box_e = self._date_box(boxes, self.v_e, 'end')
        self.v_fa = tk.StringVar()
        tk.Label(main, textvariable=self.v_fa, bg=BG, fg=MUTED, font=('Segoe UI', 8)).pack(anchor='w')

        nav = tk.Frame(main, bg=BG)
        nav.pack(fill='x', pady=(6, 4))
        prev = tk.Label(nav, text='‹', bg=BG, fg=TXT, font=('Segoe UI', 16), cursor='hand2', padx=6)
        prev.pack(side='left')
        prev.bind('<Button-1>', lambda e: self.shift(-1))
        nxt = tk.Label(nav, text='›', bg=BG, fg=TXT, font=('Segoe UI', 16), cursor='hand2', padx=6)
        nxt.pack(side='right')
        nxt.bind('<Button-1>', lambda e: self.shift(1))
        mid = tk.Frame(nav, bg=BG)
        mid.pack()
        self.v_month, self.v_year = tk.StringVar(), tk.StringVar()
        cm = ttk.Combobox(mid, textvariable=self.v_month, values=MONTHS, width=11, state='readonly')
        cm.pack(side='left', padx=4)
        cy = ttk.Combobox(mid, textvariable=self.v_year, values=[str(y) for y in range(self.today.year - 10, self.today.year + 6)],
                          width=6, state='readonly')
        cy.pack(side='left', padx=4)
        for c in (cm, cy):
            c.bind('<<ComboboxSelected>>', lambda e: self.goto_combo())
        self.v_monthfa = tk.StringVar()
        tk.Label(main, textvariable=self.v_monthfa, bg=BG, fg=MUTED, font=('Segoe UI', 8)).pack()

        self.cv = tk.Canvas(main, width=7 * self.CW, height=7 * self.CH, bg=BG, highlightthickness=0, cursor='hand2')
        self.cv.pack(pady=(4, 0))
        self.cv.bind('<Button-1>', self.click)

    def _date_box(self, parent, var, which):
        f = tk.Frame(parent, bg=BG, highlightbackground=LINE, highlightthickness=1)
        f.pack(side='left', expand=True, fill='x', padx=(0, 2) if which == 'start' else (2, 0))
        tk.Label(f, text='\U0001f4c5', bg=BG, fg=MUTED, font=('Segoe UI', 9)).pack(side='left', padx=(6, 2))
        e = tk.Entry(f, textvariable=var, relief='flat', width=13, font=('Segoe UI', 9), bg=BG, fg=TXT, insertbackground=TXT)
        e.pack(side='left', pady=5, padx=(0, 6))
        e.bind('<Return>', lambda ev: self.typed(which))
        e.bind('<FocusOut>', lambda ev: self.typed(which))
        return f

    # ---------------------------------------------------------------- data
    def _load_data_days(self):
        if not self.data_days_fn:
            return
        import threading

        def work():
            try:
                days = set(self.data_days_fn())
            except Exception:
                days = set()
            try:
                self.after(0, lambda: (setattr(self, 'data_days', days), self.redraw()))
            except Exception:
                pass
        threading.Thread(target=work, daemon=True).start()

    def minmax(self):
        if self._mm is None:
            try:
                self._mm = self.min_max() if self.min_max else (None, None)
            except Exception:
                self._mm = (None, None)
        return self._mm

    # ---------------------------------------------------------------- actions
    def range_changed(self):
        if not self.v_range.get() and self.start:
            self.end = self.start
        self.redraw()

    def set_range(self, a, b, preset=None):
        if a and b and b < a:
            a, b = b, a
        self.start, self.end = a, (b if self.v_range.get() else a)
        self.preset = preset
        if a:
            self.view = (self.end or a).replace(day=1)
        self.redraw()

    def pick_preset(self, k):
        t = self.today
        mn, mx = (None, None)
        if k in ('Min Date', 'Max Date', 'Max Week', 'Max Month'):
            mn, mx = self.minmax()
            if not mn or not mx:
                return
        if k == 'Today':
            self.set_range(t, t, k)
        elif k == 'Yesterday':
            self.set_range(t - dt.timedelta(days=1), t - dt.timedelta(days=1), k)
        elif k == 'Min Date':
            self.set_range(mn, mn if not self.v_range.get() else (self.end if self.end and self.end > mn else mn), k)
        elif k == 'Max Date':
            self.set_range(mx if not self.v_range.get() else (self.start if self.start and self.start < mx else mx), mx, k)
        elif k == 'Max Week':
            if not self.v_range.get():
                self.v_range.set(True)
                self.tog.draw()
            self.set_range(mx - dt.timedelta(days=6), mx, k)
        elif k == 'Max Month':
            if not self.v_range.get():
                self.v_range.set(True)
                self.tog.draw()
            self.set_range(mx.replace(day=1), mx, k)

    def days_preset(self, kind, var):
        try:
            n = int(var.get().strip())
        except ValueError:
            return
        if n < 1:
            return
        if not self.v_range.get():
            self.v_range.set(True)
            self.tog.draw()
        t = self.today
        if kind == 'up':
            self.set_range(t - dt.timedelta(days=n - 1), t, f'{n} days up to today')
        else:
            self.set_range(t, t + dt.timedelta(days=n - 1), f'{n} days starting today')

    def typed(self, which):
        d = _parse((self.v_s if which == 'start' else self.v_e).get())
        if not d:
            self.redraw()
            return
        if which == 'start':
            self.set_range(d, self.end if self.end and self.end >= d else d)
        else:
            self.set_range(self.start or d, d)

    def clear(self):
        self.start = self.end = None
        self.preset = None
        self.redraw()

    def shift(self, n):
        m = self.view.month - 1 + n
        self.view = dt.date(self.view.year + m // 12, m % 12 + 1, 1)
        self.redraw()

    def goto_combo(self):
        try:
            self.view = dt.date(int(self.v_year.get()), MONTHS.index(self.v_month.get()) + 1, 1)
        except ValueError:
            return
        self.redraw()

    def click(self, e):
        col, row = e.x // self.CW, e.y // self.CH - 1
        if row < 0 or not 0 <= col < 7:
            return
        d = self.cell_dates.get((row, col))
        if not d:
            return
        self.preset = None
        if not self.v_range.get():
            self.start = self.end = d
        elif self.start is None or (self.end is not None and self.end != self.start) or d < self.start:
            self.start, self.end = d, d
        else:
            self.end = d
        self.redraw()

    def apply(self):
        if not self.start:
            return
        if self.on_apply:
            self.on_apply(self.start, self.end or self.start)
        self.destroy()

    # ---------------------------------------------------------------- drawing
    def redraw(self):
        for lb_key, lb in self.preset_lbls.items():
            on = lb_key == self.preset
            lb.configure(bg=ACC if on else SIDE, fg=ACC_FG if on else TXT)
        fmt = lambda d: d.strftime('%m/%d/%Y') if d else ''
        self.v_s.set(fmt(self.start))
        self.v_e.set(fmt(self.end if self.v_range.get() else self.start))
        if self.v_range.get():          # the second box only in range mode
            self.box_e.pack(side='left', expand=True, fill='x', padx=(2, 0))
        else:
            self.box_e.pack_forget()
        self.box_s.configure(highlightbackground=ACC if self.start else LINE)
        self.box_e.configure(highlightbackground=ACC if self.end else LINE)
        if self.start:
            self.v_fa.set('Persian: ' + _jalali(self.start) + (f'  to  {_jalali(self.end)}' if self.v_range.get() and self.end and self.end != self.start else '')
                          + (f'   ({(self.end - self.start).days + 1} days)' if self.v_range.get() and self.end else ''))
        else:
            self.v_fa.set('')
        self.v_month.set(MONTHS[self.view.month - 1])
        self.v_year.set(str(self.view.year))
        j1, j2 = _jalali(self.view), _jalali((self.view.replace(day=28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1))
        self.v_monthfa.set(f'{j1[:7]} - {j2[:7]}' if j1 else '')

        cv, W, H = self.cv, self.CW, self.CH
        cv.delete('all')
        for i, n in enumerate(('Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat')):
            cv.create_text(i * W + W / 2, H / 2, text=n, fill=TXT, font=('Segoe UI', 9))
        cal = calendar.Calendar(firstweekday=6)          # Sunday first, as in the design
        self.cell_dates = {}
        a, b = self.start, (self.end if self.v_range.get() else self.start)
        for r, week in enumerate(cal.monthdatescalendar(self.view.year, self.view.month)):
            y = (r + 1) * H
            for c, d in enumerate(week):
                if d.month != self.view.month:
                    continue
                self.cell_dates[(r, c)] = d
                x = c * W
                cx, cy = x + W / 2, y + H / 2
                inside = a and b and a <= d <= b and a != b
                if inside:          # the band
                    left = x + (W / 2 if d == a or c == 0 else 0)
                    right = x + (W / 2 if d == b or c == 6 else W)
                    if c == 0 and d != a:
                        cv.create_oval(x + 2, y + 5, x + 2 + (H - 10), y + H - 5, fill=ACC_L, outline='')
                        left = x + 2 + (H - 10) / 2
                    if c == 6 and d != b:
                        cv.create_oval(x + W - 2 - (H - 10), y + 5, x + W - 2, y + H - 5, fill=ACC_L, outline='')
                        right = x + W - 2 - (H - 10) / 2
                    cv.create_rectangle(left, y + 5, right, y + H - 5, fill=ACC_L, outline='')
                end = d in (a, b) and a is not None
                rr = 13
                if end:
                    cv.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, fill=ACC, outline='')
                elif d == self.today:
                    cv.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, fill=BG, outline=ACC_T, width=2)
                weekend = c in (0, 6)
                cv.create_text(cx, cy, text=str(d.day), font=('Segoe UI', 9, 'bold' if end else 'normal'),
                               fill=ACC_FG if end else (ACC_T if weekend else TXT))
                if d in self.data_days:
                    cv.create_oval(cx - 2, cy + 9, cx + 2, cy + 13, fill=ACC_FG if end else DOT, outline='')


if __name__ == '__main__':          # try it alone:  python datepicker.py
    root = tk.Tk()
    root.geometry('300x120')
    tk.Button(root, text='Pick dates', command=lambda: DateRangePicker(root, dt.date.today() - dt.timedelta(days=7), dt.date.today(),
                                                                          on_apply=lambda a, b: print(a, b))).pack(pady=40)
    root.mainloop()
