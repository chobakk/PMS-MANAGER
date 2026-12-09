"""Chart helpers for the Tk canvases of the PMS MANAGER Importer (2026-11-24)

grow(canvas, draw)      draw(frac) is called with frac 0 -> 1 over ~400 ms (ease-out), then draw(1.0)
Zoom(canvas, full, redraw, plot)
                        mouse wheel zooms the x axis (dates) around the mouse, drag pans, double-click resets.
                        full() -> (lo, hi) numbers of the whole x range (date ordinals / indexes) or None
                        plot() -> (left, right) pixel margins of the plot area
                        .view -> (lo, hi) or None (= everything);  .rows(rows, key) keeps the rows inside the view
"""
import time

MS = 400
STEPS = 14


def ease(t):
    return 1 - (1 - t) ** 3


def grow(canvas, draw, ms=MS):
    """animate one chart; a new grow() on the same canvas replaces a running one"""
    tok = getattr(canvas, '_grow_tok', 0) + 1
    canvas._grow_tok = tok
    t0 = time.perf_counter()

    def step():
        try:
            if not canvas.winfo_exists() or canvas._grow_tok != tok:
                return
        except Exception:
            return
        t = min(1.0, (time.perf_counter() - t0) * 1000 / ms)
        canvas._grow_busy = t < 1
        try:
            draw(ease(t) if t < 1 else 1.0)
        except Exception:
            canvas._grow_tok += 1
            raise
        if t < 1:
            canvas.after(max(10, ms // STEPS), step)
    step()


def growing(canvas):
    """True while an animation runs (hover / redraws on resize skip it)"""
    return getattr(canvas, '_grow_busy', False)


class Zoom:
    def __init__(self, canvas, full, redraw, plot=lambda: (50, 20), min_span=7):
        self.c, self.full, self.redraw, self.plot, self.min_span = canvas, full, redraw, plot, min_span
        self.view = None
        self.drag = None
        self.dragging = False
        canvas.bind('<MouseWheel>', self.wheel, add='+')
        canvas.bind('<Button-4>', lambda e: self.wheel(e, 120), add='+')
        canvas.bind('<Button-5>', lambda e: self.wheel(e, -120), add='+')
        canvas.bind('<ButtonPress-1>', self.press, add='+')
        canvas.bind('<B1-Motion>', self.move, add='+')
        canvas.bind('<ButtonRelease-1>', self.release, add='+')
        canvas.bind('<Double-1>', self.reset, add='+')

    def get(self):
        f = self.full()
        if not f:
            return None
        return self.view or f

    def rows(self, rows, key):
        if not self.view:
            return rows
        lo, hi = self.view
        out = [r for r in rows if lo <= key(r) <= hi]
        return out if len(out) >= 2 else rows

    def _frac(self, x):
        L, R = self.plot()
        w = max(self.c.winfo_width() - L - R, 1)
        return min(1.0, max(0.0, (x - L) / w))

    def _set(self, lo, hi):
        f = self.full()
        if not f:
            return
        fl, fh = f
        span = hi - lo
        if span >= (fh - fl) - 1e-9:
            self.view = None
        else:
            if lo < fl:
                lo, hi = fl, fl + span
            if hi > fh:
                lo, hi = fh - span, fh
            self.view = (lo, hi)
        self.redraw()

    def wheel(self, e, delta=None):
        g = self.get()
        if not g:
            return
        d = delta if delta is not None else e.delta
        lo, hi = g
        fl, fh = self.full()
        k = 0.8 if d > 0 else 1.25
        span = min(fh - fl, max(self.min_span, (hi - lo) * k))
        fr = self._frac(e.x)
        mid = lo + fr * (hi - lo)
        self._set(mid - fr * span, mid - fr * span + span)

    def press(self, e):
        self.drag = (e.x, self.view)
        self.dragging = False

    def move(self, e):
        if not self.drag or not self.drag[1]:
            return
        x0, v = self.drag
        if abs(e.x - x0) < 3 and not self.dragging:
            return
        self.dragging = True
        L, R = self.plot()
        w = max(self.c.winfo_width() - L - R, 1)
        sh = -(e.x - x0) / w * (v[1] - v[0])
        self._set(v[0] + sh, v[1] + sh)

    def release(self, e):
        self.drag = None
        self.c.after(10, lambda: setattr(self, 'dragging', False))

    def reset(self, e=None):
        if self.view is not None:
            self.view = None
            self.redraw()

    def hint(self):
        return 'wheel = zoom · drag = move · double-click = all' if self.view is None else 'zoomed - double-click shows all'
