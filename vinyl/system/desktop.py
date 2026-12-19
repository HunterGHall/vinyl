"""The desktop window: WebView2 (through pywebview) showing the page served by this process.

The page draws its own title bar and posts messages ("drag", "min", "max", "close", and what is
playing) that are handled here. Windows specifics (resize borders on a borderless window,
taskbar buttons, window title) are done with ctypes on the window's own thread.
"""

import ctypes
import json
import os
import sys
import threading
from ctypes import wintypes
from pathlib import Path

import webview

from .. import library
from ..base import store
from ..base.store import paths
from . import mediakeys, smtc, thumbbar

APP_ID = "HunterGHall.Vinyl"  # must match AppUserModelID in installer/vinyl.iss
TITLE = "Vinyl"

GWL_STYLE, GWLP_WNDPROC = -16, -4
WS_THICKFRAME, WS_MINIMIZEBOX, WS_MAXIMIZEBOX = 0x00040000, 0x00020000, 0x00010000
WM_NCCALCSIZE, WM_NCLBUTTONDOWN, HTCAPTION = 0x0083, 0x00A1, 2
HTTOP, HTTOPLEFT, HTTOPRIGHT = 12, 13, 14
TOP_EDGES = {"resize-top": HTTOP, "resize-topleft": HTTOPLEFT, "resize-topright": HTTOPRIGHT}
WM_GETMINMAXINFO = 0x0024
WM_SIZE, SIZE_RESTORED, SIZE_MAXIMIZED = 0x0005, 0, 2
SWP_NOMOVE = 0x2
SM_CXSIZEFRAME, SM_CYSIZEFRAME, SM_CXPADDEDBORDER = 32, 33, 92
MONITOR_DEFAULTTONEAREST = 2
DEFAULT_SIZE, MIN_SIZE = (1280, 820), (960, 620)  # at 100% scaling
SW_MAXIMIZE, SW_MINIMIZE, SW_RESTORE = 3, 6, 9
SWP_NOZORDER, SWP_FRAMECHANGED = 0x4, 0x20

user32 = ctypes.WinDLL("user32")
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.SetWindowLongPtrW.restype = ctypes.c_void_p
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.CallWindowProcW.restype = LRESULT
user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.IsZoomed.argtypes = [wintypes.HWND]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.MonitorFromPoint.restype = ctypes.c_void_p
user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
user32.MonitorFromWindow.restype = ctypes.c_void_p
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.GetDpiForWindow.argtypes = [wintypes.HWND]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


class MINMAXINFO(ctypes.Structure):
    _fields_ = [(name, wintypes.POINT) for name in ("reserved", "max_size", "max_position", "min_track", "max_track")]


user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(MONITORINFO)]


def monitor_of(hwnd) -> MONITORINFO:
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST), ctypes.byref(info))
    return info


def _name_process() -> None:
    """Label the process for the Windows media overlay instead of "Unknown app"."""
    import winreg

    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\AppUserModelId\{APP_ID}") as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, "Vinyl")
    except OSError as e:
        store.warn(f"Couldn't register the app name: {e}")
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)


def _icon_path():
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    for candidate in (root / "vinyl.ico", root / "installer" / "vinyl.ico"):
        if candidate.is_file():
            return str(candidate)
    return None


# ---------------- where the window was last time ----------------


def _state_file() -> Path:
    return paths().data / "window_state.json"


def load_window_state():
    """{x, y, w, h, maximized} in physical pixels, if usable and still on a screen."""
    try:
        v = json.loads(_state_file().read_text(encoding="utf-8"))
        x, y, w, h = int(v["x"]), int(v["y"]), int(v["w"]), int(v["h"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not (300 <= w <= 20000 and 200 <= h <= 20000):
        return None
    if sys.platform == "win32" and not user32.MonitorFromPoint(wintypes.POINT(x + w // 2, y + 40), 0):
        return None  # that monitor is gone
    return {"x": x, "y": y, "w": w, "h": h, "maximized": v.get("maximized") is True}


class Shell:
    """Everything about the one window. Methods ending in _ui must run on its thread."""

    def __init__(self):
        self.window = None
        self.hwnd = 0
        self.thumbs = thumbbar.State()
        self.saved = load_window_state()
        self.save_timer = None
        self.was_maximized = False
        self.normal_size = None
        self.created_message = user32.RegisterWindowMessageW("TaskbarButtonCreated")
        self._old_proc = None
        self._proc = WNDPROC(self._wndproc)  # kept alive for as long as the window is

    def on_ui(self, action) -> None:
        from System import Action  # pythonnet, loaded by pywebview

        try:
            self.window.native.Invoke(Action(action))
        except Exception as e:  # the window is closing
            store.info(f"Window action skipped: {e}")

    # ---- window messages ----

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_NCCALCSIZE and wparam and not user32.IsZoomed(hwnd):
            # keep the resize borders on the sides and bottom, but no caption strip on top
            rect = ctypes.cast(lparam, ctypes.POINTER(wintypes.RECT)).contents
            top = rect.top
            user32.CallWindowProcW(self._old_proc, hwnd, msg, wparam, lparam)
            rect.top = top
            return 0
        if msg == WM_GETMINMAXINFO:
            # a borderless window would maximize over the taskbar: fit it to the work area instead
            result = user32.CallWindowProcW(self._old_proc, hwnd, msg, wparam, lparam)
            self._fit_work_area(hwnd, ctypes.cast(lparam, ctypes.POINTER(MINMAXINFO)).contents)
            return result
        if msg == WM_SIZE and wparam in (SIZE_RESTORED, SIZE_MAXIMIZED):
            if wparam == SIZE_MAXIMIZED:
                if not self.was_maximized and self.saved:
                    self.normal_size = (self.saved["w"], self.saved["h"])
                self.was_maximized = True
            elif self.was_maximized:
                self.was_maximized = False
                self._put_size_back()
        if msg == self.created_message:
            self.add_buttons_ui()
        key = thumbbar.event_for(msg, wparam)
        if key:
            # not on this thread: evaluate_js waits for the page, which needs this thread
            threading.Thread(
                target=self.window.evaluate_js, args=(f"window.__thumb && window.__thumb('{key}')",), daemon=True
            ).start()
        return user32.CallWindowProcW(self._old_proc, hwnd, msg, wparam, lparam)

    def _put_size_back(self) -> None:
        """pywebview's window doesn't know about the resize border added here, and after being maximized
        it comes back a little smaller each time. Once it has finished, give it its size again (Windows
        has already chosen the position)."""
        size = self.normal_size
        if not size:
            return

        def apply():
            if not user32.IsZoomed(self.hwnd) and not user32.IsIconic(self.hwnd):
                user32.SetWindowPos(self.hwnd, None, 0, 0, size[0], size[1], SWP_NOMOVE | SWP_NOZORDER)

        timer = threading.Timer(0.15, lambda: self.on_ui(apply))
        timer.daemon = True
        timer.start()

    def _fit_work_area(self, hwnd, limits: MINMAXINFO) -> None:
        monitor = monitor_of(hwnd)
        padded = user32.GetSystemMetrics(SM_CXPADDEDBORDER)
        bx, by = user32.GetSystemMetrics(SM_CXSIZEFRAME) + padded, user32.GetSystemMetrics(SM_CYSIZEFRAME) + padded
        work, screen = monitor.rcWork, monitor.rcMonitor
        limits.max_position.x, limits.max_position.y = work.left - screen.left - bx, work.top - screen.top - by
        limits.max_size.x, limits.max_size.y = work.right - work.left + 2 * bx, work.bottom - work.top + 2 * by
        scale = (user32.GetDpiForWindow(hwnd) or 96) / 96
        limits.min_track.x, limits.min_track.y = int(MIN_SIZE[0] * scale), int(MIN_SIZE[1] * scale)

    def add_buttons_ui(self) -> None:
        try:
            thumbbar.add_buttons(self.hwnd, self.thumbs)
            store.info("Taskbar buttons added")
        except OSError as e:
            store.warn(f"Taskbar buttons not added: {e}")

    def setup_ui(self) -> None:
        self.hwnd = self.window.native.Handle.ToInt64()
        self._old_proc = user32.SetWindowLongPtrW(self.hwnd, GWLP_WNDPROC, ctypes.cast(self._proc, ctypes.c_void_p))
        style = user32.GetWindowLongPtrW(self.hwnd, GWL_STYLE)
        user32.SetWindowLongPtrW(self.hwnd, GWL_STYLE, style | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX)
        flags = SWP_FRAMECHANGED | SWP_NOZORDER
        s = self.saved
        if s:
            user32.SetWindowPos(self.hwnd, None, s["x"], s["y"], s["w"], s["h"], flags)
            if s["maximized"]:
                user32.ShowWindow(self.hwnd, SW_MAXIMIZE)
        else:  # first start: the default size, centred on the screen it opened on
            work = monitor_of(self.hwnd).rcWork
            scale = (user32.GetDpiForWindow(self.hwnd) or 96) / 96
            w = min(int(DEFAULT_SIZE[0] * scale), work.right - work.left)
            h = min(int(DEFAULT_SIZE[1] * scale), work.bottom - work.top)
            x, y = work.left + (work.right - work.left - w) // 2, work.top + (work.bottom - work.top - h) // 2
            user32.SetWindowPos(self.hwnd, None, x, y, w, h, flags)
        self.add_buttons_ui()

    # ---- remembering the window's place ----

    def save_place_ui(self) -> None:
        if not self.hwnd or user32.IsIconic(self.hwnd):
            return
        maximized = bool(user32.IsZoomed(self.hwnd))
        if maximized and self.saved:
            self.saved = {**self.saved, "maximized": True}  # keep the size to return to
        else:
            r = wintypes.RECT()
            if not user32.GetWindowRect(self.hwnd, ctypes.byref(r)):
                return
            self.saved = {"x": r.left, "y": r.top, "w": r.right - r.left, "h": r.bottom - r.top, "maximized": maximized}
        try:
            _state_file().write_text(json.dumps(self.saved, indent=2), encoding="utf-8")
        except OSError as e:
            store.warn(f"Couldn't save the window position: {e}")

    def changed(self, *_) -> None:
        """A move or resize: save once things have been quiet for a moment."""
        if self.save_timer:
            self.save_timer.cancel()
        self.save_timer = threading.Timer(0.5, lambda: self.on_ui(self.save_place_ui))
        self.save_timer.daemon = True
        self.save_timer.start()

    # ---- messages from the page ----

    def message_ui(self, message: str) -> None:
        if message == "drag":
            user32.ReleaseCapture()
            user32.PostMessageW(self.hwnd, WM_NCLBUTTONDOWN, HTCAPTION, 0)
        elif message in TOP_EDGES:
            # the top edge has no native border (the title bar is the page's), so the page has a strip there
            if not user32.IsZoomed(self.hwnd):
                user32.ReleaseCapture()
                user32.PostMessageW(self.hwnd, WM_NCLBUTTONDOWN, TOP_EDGES[message], 0)
        elif message == "min":
            user32.ShowWindow(self.hwnd, SW_MINIMIZE)
        elif message == "max":
            user32.ShowWindow(self.hwnd, SW_RESTORE if user32.IsZoomed(self.hwnd) else SW_MAXIMIZE)

    def now_playing(self, message: str) -> None:
        """"np<TAB>playing<TAB>liked<TAB>repeat<TAB>Title<TAB>Artist"."""
        fields = (message.split("\t", 5) + [""] * 6)[1:6]
        playing, liked, repeat, title, artist = fields[0] == "1", fields[1] == "1", fields[2], fields[3].strip(), fields[4].strip()
        label = TITLE
        if playing and title:
            label = f"{title} — {artist}" if artist else title
        self.thumbs = thumbbar.State(playing, liked, repeat if repeat in ("all", "one") else "off")

        def apply():
            self.window.native.Text = label  # what Alt+Tab and the taskbar show
            thumbbar.set_state(self.hwnd, self.thumbs)

        self.on_ui(apply)

    def post(self, message) -> None:
        if not isinstance(message, str):
            return
        if message == "close":
            self.on_ui(self.save_place_ui)
            self.window.destroy()
        elif message.startswith("np\t"):
            self.now_playing(message)
        else:
            self.on_ui(lambda: self.message_ui(message))


class Api:
    """What the page can call. pywebview exposes public members, so there is only the one."""

    def __init__(self, shell: Shell):
        self._shell = shell

    def post(self, message):
        self._shell.post(message)


def _serve(port: int) -> None:
    from ..server import routes

    routes.desktop_mode = True
    try:
        server = routes.make_server(port)
    except OSError as e:
        store.error(f"Couldn't listen on port {port}: {e}")  # another copy is already serving
        return
    library.start_services()
    threading.Thread(target=server.serve_forever, daemon=True).start()


def browser_args(current: str, ours: str) -> str:
    """The web view's extra arguments: ours win over any of the same switches already in the environment. A copy of Vinyl
    started by an older Vinyl (after an update, say) inherits that one's arguments, which must not stop ours applying."""
    names = {a.split("=")[0] for a in ours.split()}
    kept = [a for a in current.split() if a.split("=")[0] not in names]
    return " ".join(kept + ours.split())


def run(port: int) -> None:
    if sys.platform != "win32":
        raise RuntimeError("The desktop window needs Windows; use --web elsewhere.")
    ctypes.windll.shcore.SetProcessDpiAwareness(2)  # positions are saved in real pixels
    _name_process()
    mediakeys.start()
    _serve(port)

    shell = Shell()
    window = webview.create_window(
        TITLE, f"http://127.0.0.1:{port}", js_api=Api(shell), width=DEFAULT_SIZE[0], height=DEFAULT_SIZE[1], min_size=MIN_SIZE,
        frameless=True, easy_drag=False, background_color="#0b0b0d", text_select=True,
    )
    shell.window = window

    def before_show():
        shell.on_ui(shell.setup_ui)

    window.events.shown += before_show
    window.events.moved += shell.changed
    window.events.resized += shell.changed
    window.events.closing += lambda: shell.save_place_ui() if shell.hwnd else None
    # a music player may start playing without a click first (the taskbar and media-key buttons do)
    args = "--autoplay-policy=no-user-gesture-required"
    if smtc.start():  # Vinyl publishes the media overlay itself, named "Vinyl"; keep the web view from adding an "Unknown app" one
        args += " --disable-features=MediaSessionService,GlobalMediaControls,HardwareMediaKeyHandling"
    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = browser_args(os.environ.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", ""), args)
    debug_port = os.environ.get("VINYL_DEBUG_PORT", "")
    if debug_port.isdigit():  # testing aid: inspect the window from outside
        webview.settings["REMOTE_DEBUGGING_PORT"] = int(debug_port)
    # a persistent profile, so Windows shows track details in the media overlay and settings stick
    webview.start(private_mode=False, storage_path=str(paths().data / "webview"), icon=_icon_path())
