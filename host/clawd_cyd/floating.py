"""Keeps on-screen Clawd on top without a frame, on Windows.

Edge and Chrome draw a title bar on every window, and a page cannot turn it off. So the frame style is taken off the
window from here, and what they still draw outside the page is cut away with a window region."""
import ctypes
import sys
import time
from ctypes import wintypes as w

from .tray import CHROMIUM, user32

TITLE = "Clawd"  # of pet.html
FRAME = 0xCF0000  # WS_OVERLAPPEDWINDOW: caption, borders and buttons
SIZE = (360, 240)
SMALLEST = 260  # the strip with its buttons still has a place to hold it
before: dict = {}  # window: where it was with its frame
known: dict = {}  # window: its edges, as last measured
moving: set = set()  # windows that follow the mouse now


class Windows:
    """The calls that are needed, with this thread working in real pixels."""
    def __enter__(self):
        u, P, i = user32(), ctypes.c_void_p, ctypes.c_int
        self.u, self.g, self.d = u, ctypes.WinDLL("gdi32"), ctypes.WinDLL("dwmapi")
        for f, res, *args in (
                (u.GetForegroundWindow, w.HWND), (u.GetClassNameW, i, w.HWND, w.LPWSTR, i), (u.GetWindowTextW, i, w.HWND, w.LPWSTR, i),
                (u.FindWindowExW, w.HWND, w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR), (u.GetWindowRect, w.BOOL, w.HWND, P),
                (u.GetWindowLongPtrW, ctypes.c_ssize_t, w.HWND, i), (u.SetWindowLongPtrW, ctypes.c_ssize_t, w.HWND, i, ctypes.c_ssize_t),
                (u.SetWindowPos, w.BOOL, w.HWND, P, i, i, i, i, w.UINT), (u.SetWindowRgn, i, w.HWND, w.HRGN, w.BOOL),
                (u.GetWindowRgnBox, i, w.HWND, P), (u.GetDpiForWindow, w.UINT, w.HWND), (u.GetAsyncKeyState, ctypes.c_short, i),
                (self.g.CreateRectRgn, w.HRGN, i, i, i, i), (self.d.DwmSetWindowAttribute, ctypes.c_long, w.HWND, w.DWORD, P, w.DWORD)):
            f.restype, f.argtypes = res, args
        self.old = u.SetThreadDpiAwarenessContext(P(-4)) if hasattr(u, "SetThreadDpiAwarenessContext") else None
        return self

    def __exit__(self, *_):
        if self.old:
            self.u.SetThreadDpiAwarenessContext(self.old)

    def rect(self, h):
        r = w.RECT()
        self.u.GetWindowRect(h, ctypes.byref(r))
        return r.left, r.top, r.right, r.bottom

    def ours(self):
        """All Clawd windows, the front one first. A page in a browser tab has the browser's name in its title too."""
        out, h = [], None
        while h := self.u.FindWindowExW(None, h, CHROMIUM, TITLE):
            if self.u.IsWindowVisible(h):
                out.append(h)
        return out

    def floats(self, h):
        return not self.u.GetWindowLongPtrW(h, -16) & 0xC00000  # GWL_STYLE, WS_CAPTION

    def edges(self, h, page=None):
        """How far the page is from each side of its window, or None. page is the size it says it has: the browser
        does not always have a window for the page that could be measured."""
        e = self.measured(h)
        if not e and page:
            a = self.rect(h)
            side = (a[2] - a[0] - page[0]) // 2  # as wide on the left, the right and below
            top = a[3] - a[1] - page[1] - side
            e = (side, top, side, side) if 0 <= side < 50 and 0 <= top < 200 else None
        if e:
            known[h] = e
        return known.get(h)

    def measured(self, h):
        page = self.u.FindWindowExW(h, None, "Chrome_RenderWidgetHostHWND", None)
        if not page:
            return None
        a, b = self.rect(h), self.rect(page)
        return b[0] - a[0], b[1] - a[1], a[2] - b[2], a[3] - b[3]

    def cut(self, h, e, width, height):
        """Show only the page of a window that is this big."""
        self.u.SetWindowRgn(h, self.g.CreateRectRgn(e[0], e[1], width - e[2], height - e[3]), True)

    def style(self, h, frame: bool):
        s = self.u.GetWindowLongPtrW(h, -16)
        self.u.SetWindowLongPtrW(h, -16, s | FRAME if frame else s & ~FRAME)
        kind = ctypes.c_int(0 if frame else 1)  # Windows 11 paints a see-through pane behind the whole window
        self.d.DwmSetWindowAttribute(h, 38, ctypes.byref(kind), 4)

    # ---- what the buttons do ----
    def pin(self, h, page):
        known.pop(h, None)
        if self.u.IsIconic(h) or self.edges(h, page) is None:
            return
        self.u.ShowWindow(h, 9)  # not maximized
        x, y, right, bottom = before[h] = self.rect(h)
        self.style(h, False)
        self.u.SetWindowPos(h, -1, 0, 0, 0, 0, 0x23)  # on top; same place and size, new frame
        time.sleep(0.3)  # the browser lays its page out again
        e, k = self.edges(h), self.u.GetDpiForWindow(h) / 96
        width, height = round(SIZE[0] * k) + e[0] + e[2], round(SIZE[1] * k) + e[1] + e[3]
        self.cut(h, e, width, height)
        self.u.SetWindowPos(h, -1, right - width, y, width, height, 0)

    def unpin(self, h):
        now = self.rect(h)
        x, y, right, bottom = before.pop(h, (now[0], now[1], now[0] + 520, now[1] + 400))
        self.u.SetWindowRgn(h, None, True)
        self.style(h, True)
        self.u.SetWindowPos(h, -2, x, y, right - x, bottom - y, 0x20)

    def fit(self, h, page):
        """The page has another size now."""
        e, r = self.edges(h, page), self.rect(h)
        if e and h not in moving:
            self.cut(h, e, r[2] - r[0], r[3] - r[1])

    def drag(self, h, size: bool):
        """Follows the mouse until its button is let go."""
        e, (x, y, right, bottom), start, at = self.edges(h), self.rect(h), w.POINT(), w.POINT()
        if e is None:
            return
        self.u.GetCursorPos(ctypes.byref(start))
        least = round(SMALLEST * self.u.GetDpiForWindow(h) / 96)
        button, end, last = 2 if self.u.GetSystemMetrics(23) else 1, time.monotonic() + 60, (0, 0)  # 23: buttons swapped
        while self.u.GetAsyncKeyState(button) < 0 and time.monotonic() < end:
            self.u.GetCursorPos(ctypes.byref(at))
            by = at.x - start.x, at.y - start.y
            if by != last:
                last = by
                if size:
                    page = max(least, right - x - e[0] - e[2] + max(by[0], by[1] * 3 // 2))
                    width, height = page + e[0] + e[2], page * 2 // 3 + e[1] + e[3]
                    self.cut(h, e, width, height)
                    self.u.SetWindowPos(h, None, 0, 0, width, height, 0x16)  # same place and order, not activated
                else:
                    self.u.SetWindowPos(h, None, x + by[0], y + by[1], 0, 0, 0x15)
            time.sleep(0.01)

    def keep(self, h):
        """Cut again if something changed it, like a screen with another scale."""
        e, box, r = self.edges(h), w.RECT(), self.rect(h)
        if e is None or self.u.IsIconic(h) or h in moving:
            return
        width, height = r[2] - r[0], r[3] - r[1]
        self.u.GetWindowRgnBox(h, ctypes.byref(box))
        if (box.left, box.top, box.right, box.bottom) != (e[0], e[1], width - e[2], height - e[3]):
            self.cut(h, e, width, height)


def do(what: str, page=None) -> dict:
    """what: state, pin, unpin, fit, move, size or close. page: its width and height in real pixels. Says if there is a window to work on, and if it is pinned now."""
    if sys.platform != "win32":
        return {"found": False, "pinned": False}
    with Windows() as win:
        all = win.ours()
        if not all:
            return {"found": False, "pinned": False}
        front = win.u.GetForegroundWindow()
        h = front if front in all else all[0]
        if what == "pin" and not win.floats(h):
            win.pin(h, page)
        elif what == "unpin" and win.floats(h):
            win.unpin(h)
        elif what == "fit" and win.floats(h):
            win.fit(h, page)
        elif what in ("move", "size") and win.floats(h):
            moving.add(h)
            try:
                win.drag(h, what == "size")
            finally:
                moving.discard(h)
            time.sleep(0.15)  # the page follows a moment later
            win.keep(h)
        elif what == "close":
            win.u.PostMessageW(h, 0x10, 0, 0)
        return {"found": True, "pinned": win.floats(h)}


def keep(stop=False):
    """Now and then while running. stop: give the frames back, as nothing can move the windows any more."""
    with Windows() as win:
        for h in win.ours():
            if win.floats(h):
                win.unpin(h) if stop else win.keep(h)
