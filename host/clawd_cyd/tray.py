"""Clawd's icon next to the Windows clock. Plain Win32 calls, on a thread of its own with its own message loop."""
import ctypes
import logging
import struct
import sys
import threading
import zlib
from ctypes import wintypes as w

log = logging.getLogger("clawd")
WM_DESTROY, WM_CLOSE, WM_CONTEXTMENU, WM_TIMER, WM_LBUTTONUP, WM_RBUTTONUP = 2, 0x10, 0x7B, 0x113, 0x202, 0x205
WM_ICON, WM_TEXT = 0x8001, 0x8002  # our own: something happened on the icon, the text changed
OPEN, PET, QUIT, UPDATE = 1, 2, 3, 4
BALLOON_CLICKED = 0x405
CHROMIUM = "Chrome_WidgetWin_1"  # window class of Edge and Chrome


def png(k: int) -> bytes:
    """Clawd on a 16 by 16 grid, k pixels per cell. Also used for the installer's icon."""
    def pixel(x, y):
        if x in (5, 10) and y in (5, 6):
            return b"\x08\x08\x08\xff"
        body = 3 <= y <= 10 and 3 <= x <= 12 or 5 <= y <= 7 and 1 <= x <= 14 or y in (11, 12) and x in (4, 5, 10, 11)
        return b"\xd9\x77\x57\xff" if body else bytes(4)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = b"".join((b"\0" + b"".join(pixel(x, y) * k for x in range(16))) * k for y in range(16))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 16 * k, 16 * k, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))


def describe(state: dict, on: list) -> str:
    """The text shown when the mouse is over the icon. Windows keeps 127 characters."""
    doing = ", ".join(x for x in (state.get("l"), state.get("p")) if x)
    names = {"usb": "USB", "wifi": "WiFi", "ble": "Bluetooth"}
    board = f"{len(on)} boards connected" if len(on) > 1 else f"Board on {names[on[0]]}" if on else "No board connected"
    return f"{doing[:80]}\n{board}".strip()


class IconData(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("hWnd", w.HWND), ("uID", w.UINT), ("uFlags", w.UINT), ("uCallbackMessage", w.UINT),
                ("hIcon", w.HICON), ("szTip", w.WCHAR * 128), ("dwState", w.DWORD), ("dwStateMask", w.DWORD),
                ("szInfo", w.WCHAR * 256), ("uVersion", w.UINT), ("szInfoTitle", w.WCHAR * 64), ("dwInfoFlags", w.DWORD),
                ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", w.HICON)]


def user32():
    """Our own copy, so these types do not touch other users of ctypes.windll."""
    u, P = ctypes.WinDLL("user32", use_last_error=True), ctypes.c_void_p
    for name, res, *args in (
            ("DefWindowProcW", ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM), ("RegisterClassW", w.ATOM, P),
            ("CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, *[ctypes.c_int] * 4, w.HWND, w.HMENU, w.HINSTANCE, P),
            ("DestroyWindow", w.BOOL, w.HWND), ("PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM),
            ("GetMessageW", ctypes.c_int, P, w.HWND, w.UINT, w.UINT), ("DispatchMessageW", ctypes.c_ssize_t, P),
            ("SetTimer", P, w.HWND, P, w.UINT, P), ("KillTimer", w.BOOL, w.HWND, P),
            ("CreateIconFromResourceEx", w.HICON, ctypes.c_char_p, w.DWORD, w.BOOL, w.DWORD, ctypes.c_int, ctypes.c_int, w.UINT),
            ("DestroyIcon", w.BOOL, w.HICON), ("CreatePopupMenu", w.HMENU), ("DestroyMenu", w.BOOL, w.HMENU),
            ("AppendMenuW", w.BOOL, w.HMENU, w.UINT, P, w.LPCWSTR), ("SetMenuDefaultItem", w.BOOL, w.HMENU, w.UINT, w.UINT),
            ("TrackPopupMenu", ctypes.c_int, w.HMENU, w.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND, P),
            ("GetCursorPos", w.BOOL, P), ("SetForegroundWindow", w.BOOL, w.HWND), ("RegisterWindowMessageW", w.UINT, w.LPCWSTR),
            ("FindWindowW", w.HWND, w.LPCWSTR, w.LPCWSTR), ("IsWindowVisible", w.BOOL, w.HWND), ("IsIconic", w.BOOL, w.HWND),
            ("ShowWindow", w.BOOL, w.HWND, ctypes.c_int), ("SetThreadDpiAwarenessContext", P, P)):
        f = getattr(u, name, None)  # the last one is missing on the oldest Windows 10
        if f:
            f.restype, f.argtypes = res, args
    return u


def to_front(title: str) -> bool:
    """Brings back a window of ours that is still open, instead of opening a second one."""
    if sys.platform != "win32":
        return False
    u = user32()
    hwnd = u.FindWindowW(CHROMIUM, title)
    if not hwnd or not u.IsWindowVisible(hwnd):
        return False
    if u.IsIconic(hwnd):
        u.ShowWindow(hwnd, 9)  # SW_RESTORE
    u.SetForegroundWindow(hwnd)  # if Windows refuses, its taskbar button blinks
    return True


class Tray:
    """actions: what to do for OPEN, PET, UPDATE and QUIT. They run on the icon's thread."""
    def __init__(self, actions: dict):
        self.actions, self.text, self.hwnd, self.shown = actions, "TokenChonk", None, False
        self.update = ""  # the version on offer
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self.main, name="tray", daemon=True)
        self.thread.start()

    # ---- called from the rest of the program ----
    def say(self, text: str):
        if text != self.text:
            self.text = text
            if self.hwnd:
                self.u.PostMessageW(self.hwnd, WM_TEXT, 0, 0)

    def tell(self, title: str, text: str):
        """A Windows notification; clicking it opens the control panel."""
        self.ready.wait(2)
        if self.shown:
            d = IconData(cbSize=ctypes.sizeof(IconData), hWnd=self.hwnd, uID=1, uFlags=0x10, dwInfoFlags=0x4, hBalloonIcon=self.icon)
            d.szInfoTitle, d.szInfo = title[:63], text[:255]
            self.notify(1, ctypes.byref(d))

    def close(self):
        self.ready.wait(2)
        if self.hwnd:
            self.u.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
        self.thread.join(3)

    # ---- on its own thread ----
    def main(self):
        try:
            self.build()
        except Exception:  # Clawd works without an icon
            log.exception("no tray icon")
            return
        finally:
            self.ready.set()
        msg = w.MSG()
        while self.u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            self.u.DispatchMessageW(ctypes.byref(msg))

    def build(self):
        proc_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

        class WndClass(ctypes.Structure):
            _fields_ = [("style", w.UINT), ("lpfnWndProc", proc_type), ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                        ("hInstance", w.HINSTANCE), ("hIcon", w.HICON), ("hCursor", w.HANDLE), ("hbrBackground", w.HANDLE),
                        ("lpszMenuName", w.LPCWSTR), ("lpszClassName", w.LPCWSTR)]
        self.u = user32()
        self.notify = ctypes.WinDLL("shell32").Shell_NotifyIconW
        self.notify.argtypes, self.notify.restype = (w.DWORD, ctypes.POINTER(IconData)), w.BOOL
        if hasattr(self.u, "SetThreadDpiAwarenessContext"):
            self.u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-2))  # real pixels: a sharp icon and menu
        k = max(1, round(self.u.GetSystemMetrics(49) / 16))  # SM_CXSMICON
        data = png(k)
        self.icon = self.u.CreateIconFromResourceEx(data, len(data), True, 0x30000, 16 * k, 16 * k, 0)
        self.proc = proc_type(self.on_message)  # kept, or Python frees it while Windows still calls it
        self.restarted = self.u.RegisterWindowMessageW("TaskbarCreated")
        cls = WndClass(lpfnWndProc=self.proc, lpszClassName=f"TokenChonkTray{id(self)}")
        if not self.u.RegisterClassW(ctypes.byref(cls)):
            raise ctypes.WinError(ctypes.get_last_error())
        # A normal, never shown window: one for messages only is not told when the taskbar restarts.
        self.hwnd = self.u.CreateWindowExW(0, cls.lpszClassName, "TokenChonk tray", 0, 0, 0, 0, 0, None, None, None, None)
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        self.show()

    def data(self):
        d = IconData(cbSize=ctypes.sizeof(IconData), hWnd=self.hwnd, uID=1, uFlags=7, uCallbackMessage=WM_ICON, hIcon=self.icon)
        d.szTip = self.text[:127]
        return ctypes.byref(d)

    def show(self):
        # Change it, or add it if it is not there: a new taskbar has none, but Windows also says so when it kept ours.
        self.shown = bool(self.notify(1, self.data()) or self.notify(0, self.data()))
        if self.shown:
            self.u.KillTimer(self.hwnd, 1)
        else:
            self.u.SetTimer(self.hwnd, 1, 3000, None)  # right after signing in there may be no taskbar yet

    def on_message(self, hwnd, msg, wp, lp):
        try:
            if msg == WM_ICON:
                if lp in (WM_LBUTTONUP, BALLOON_CLICKED):
                    self.act(OPEN)
                elif lp in (WM_RBUTTONUP, WM_CONTEXTMENU):
                    self.menu()
                return 0
            if msg in (WM_TEXT, WM_TIMER, self.restarted):
                self.show()
                return 0
            if msg == WM_DESTROY:
                self.notify(2, self.data())  # NIM_DELETE
                self.u.DestroyIcon(self.icon)
                self.hwnd = None
                self.u.PostQuitMessage(0)
                return 0
        except Exception:
            log.exception("tray")
        return self.u.DefWindowProcW(hwnd, msg, wp, lp)

    def menu(self):
        m, at = self.u.CreatePopupMenu(), w.POINT()
        for flags, item, text in ((3, 0, self.text.split("\n")[0].replace("&", "&&")), (0x800, 0, None),  # greyed, separator
                                  *([(0, UPDATE, f"Update to {self.update}")] if self.update else []),
                                  (0, OPEN, "Open control panel"), (0, PET, "Clawd on screen"), (0x800, 0, None), (0, QUIT, "Quit")):
            self.u.AppendMenuW(m, flags, item, text)
        self.u.SetMenuDefaultItem(m, OPEN, 0)
        self.u.GetCursorPos(ctypes.byref(at))
        self.u.SetForegroundWindow(self.hwnd)  # or the menu stays when you click elsewhere
        pick = self.u.TrackPopupMenu(m, 0x182, at.x, at.y, 0, self.hwnd, None)  # returns the choice, sends nothing
        self.u.DestroyMenu(m)
        if pick:
            self.act(pick)

    def act(self, what):
        log.info("tray: %s", {OPEN: "open", PET: "pet", QUIT: "quit", UPDATE: "update"}[what])
        self.actions[what]()
