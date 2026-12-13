"""Taskbar thumbnail buttons (Windows): Like, Previous, Play/Pause, Next and Repeat under the
preview you get when you hover Vinyl's taskbar icon.

Windows hands out the buttons through the ITaskbarList3 COM interface, called here directly
through its vtable with ctypes. Clicks arrive as WM_COMMAND messages on the window, which the
desktop module passes to `event_for`. Everything that talks to COM must run on the window thread.
"""

import ctypes
import sys
from dataclasses import dataclass
from functools import lru_cache

ID_PREV, ID_PLAY, ID_NEXT, ID_LIKE, ID_REPEAT = 1, 2, 3, 4, 5
KEYS = {ID_PREV: "prev", ID_PLAY: "play_pause", ID_NEXT: "next", ID_LIKE: "like", ID_REPEAT: "repeat"}
WM_COMMAND = 0x0111
THBN_CLICKED = 0x1800
THB_ICON, THB_TOOLTIP, THB_FLAGS = 0x2, 0x4, 0x8
SIZE = 32  # drawn at 32 px; Windows scales it down

# vtable slots: IUnknown 0-2, ITaskbarList 3-7, ITaskbarList2 8, ITaskbarList3 9-20
SLOT_HR_INIT, SLOT_ADD_BUTTONS, SLOT_UPDATE_BUTTONS = 3, 15, 16


@dataclass
class State:
    playing: bool = False
    liked: bool = False
    repeat: str = "off"  # off | all | one


def event_for(msg: int, wparam: int):
    """The page key ("play_pause", "like"...) for a button-click message, else None."""
    if msg == WM_COMMAND and (wparam >> 16) & 0xFFFF == THBN_CLICKED:
        return KEYS.get(wparam & 0xFFFF)
    return None


# ---------------------------------------------------------------- icons


def _in_triangle(p, a, b, c) -> bool:
    def side(p1, p2, p3):
        return (p1[0] - p3[0]) * (p2[1] - p3[1]) - (p2[0] - p3[0]) * (p1[1] - p3[1])

    d1, d2, d3 = side(p, a, b), side(p, b, c), side(p, c, a)
    return not ((d1 < 0 or d2 < 0 or d3 < 0) and (d1 > 0 or d2 > 0 or d3 > 0))


def _in_heart(x, y, scale) -> bool:
    u = (x - 16) / (9.5 * scale)
    v = (17 - y) / (9.5 * scale) - (0.04 if scale < 1 else 0)
    a = u * u + v * v - 1
    return a * a * a - u * u * v * v * v <= 0


def _rounded_rect(x, y, hx, hy, r) -> float:
    qx, qy = abs(x - 16) - (hx - r), abs(y - 16) - (hy - r)
    return (max(qx, 0) ** 2 + max(qy, 0) ** 2) ** 0.5 + min(max(qx, qy), 0) - r


def _inside(glyph: str, x: float, y: float) -> bool:
    def bar(x0, x1):
        return x0 <= x <= x1 and 7 <= y <= 25

    p = (x, y)
    if glyph == "play":
        return _in_triangle(p, (11, 6), (11, 26), (26, 16))
    if glyph == "pause":
        return bar(9, 14.5) or bar(17.5, 23)
    if glyph == "prev":
        return bar(7, 10.5) or _in_triangle(p, (25, 6), (25, 26), (12, 16))
    if glyph == "next":
        return bar(21.5, 25) or _in_triangle(p, (7, 6), (7, 26), (20, 16))
    if glyph == "heart_on":
        return _in_heart(x, y, 1.0)
    if glyph == "heart":
        return _in_heart(x, y, 1.0) and not _in_heart(x, y, 0.66)
    # repeat / repeat_one: a rounded loop with an arrowhead where it is open
    ring = abs(_rounded_rect(x, y, 11.5, 7.5, 4.5)) <= 1.4
    gap = (x > 19.5 and y < 12.5) or (x < 12.5 and y > 19.5)
    arrows = _in_triangle(p, (19, 4.2), (19, 12.8), (26.5, 8.5)) or _in_triangle(p, (13, 19.2), (13, 27.8), (5.5, 23.5))
    one = glyph == "repeat_one" and (
        (15.2 <= x <= 16.9 and 12 <= y <= 20) or _in_triangle(p, (15.2, 12), (15.2, 14.8), (12.6, 14.8))
    )
    return (ring and not gap) or arrows or one


@lru_cache(maxsize=None)
def render(glyph: str, dim: bool = False) -> bytes:
    """The glyph as BGRA pixels: light fill with a soft dark edge. `dim` draws it greyed."""
    cover = [
        sum(_inside(glyph, x + (sx + 0.5) / 4, y + (sy + 0.5) / 4) for sy in range(4) for sx in range(4)) / 16
        for y in range(SIZE)
        for x in range(SIZE)
    ]
    light, dark, strength = (150, 28, 0.7) if dim else (240, 28, 1.0)
    out = bytearray()
    for y in range(SIZE):
        for x in range(SIZE):
            f = cover[y * SIZE + x]
            near = max(
                cover[ny * SIZE + nx]
                for ny in range(max(y - 1, 0), min(y + 2, SIZE))
                for nx in range(max(x - 1, 0), min(x + 2, SIZE))
            )
            alpha = max(f, 0.55 * near) * strength
            c = int(light * f + dark * (1 - f))
            out += bytes((c, c, c, int(alpha * 255)))
    return bytes(out)


# ---------------------------------------------------------------- COM

if sys.platform == "win32":
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("d1", wintypes.DWORD), ("d2", wintypes.WORD), ("d3", wintypes.WORD), ("d4", ctypes.c_ubyte * 8)]

    class THUMBBUTTON(ctypes.Structure):
        _fields_ = [
            ("mask", wintypes.UINT), ("id", wintypes.UINT), ("bitmap", wintypes.UINT), ("icon", ctypes.c_void_p),
            ("tip", wintypes.WCHAR * 260), ("flags", wintypes.UINT),
        ]

    class ICONINFO(ctypes.Structure):
        _fields_ = [("is_icon", wintypes.BOOL), ("x", wintypes.DWORD), ("y", wintypes.DWORD),
                    ("mask", ctypes.c_void_p), ("color", ctypes.c_void_p)]

    CLSID_TASKBAR_LIST = GUID(0x56FDF344, 0xFD6D, 0x11D0, (0x95, 0x8A, 0x00, 0x60, 0x97, 0xC9, 0xA0, 0x90))
    IID_TASKBAR_LIST3 = GUID(0xEA1AFB91, 0x9E28, 0x4B86, (0x90, 0xE9, 0x9E, 0x9F, 0x8A, 0x5E, 0xEF, 0xAF))

    _gdi32 = ctypes.WinDLL("gdi32")
    _user32 = ctypes.WinDLL("user32")
    _ole32 = ctypes.WinDLL("ole32")
    _gdi32.CreateBitmap.restype = ctypes.c_void_p
    _gdi32.CreateBitmap.argtypes = [ctypes.c_int, ctypes.c_int, wintypes.UINT, wintypes.UINT, ctypes.c_char_p]
    _gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
    _user32.CreateIconIndirect.restype = ctypes.c_void_p
    _user32.CreateIconIndirect.argtypes = [ctypes.POINTER(ICONINFO)]
    _ole32.CoCreateInstance.restype = ctypes.c_long
    _ole32.CoCreateInstance.argtypes = [ctypes.POINTER(GUID), ctypes.c_void_p, wintypes.DWORD,
                                        ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]

    _taskbar = {"list": None, "icons": None}

    def _make_icon(glyph: str, dim: bool = False):
        color = _gdi32.CreateBitmap(SIZE, SIZE, 1, 32, render(glyph, dim))
        mask = _gdi32.CreateBitmap(SIZE, SIZE, 1, 1, bytes(SIZE * SIZE // 8))
        info = ICONINFO(True, 0, 0, mask, color)
        icon = _user32.CreateIconIndirect(ctypes.byref(info))
        _gdi32.DeleteObject(color)
        _gdi32.DeleteObject(mask)
        return icon

    def _method(obj, slot, *argtypes):
        vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        return ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)(vtable[slot])

    def _button(ident: int, icon, tip: str) -> THUMBBUTTON:
        return THUMBBUTTON(THB_ICON | THB_TOOLTIP | THB_FLAGS, ident, 0, icon, tip, 0)

    def _changing(icons: dict, state: State) -> list:
        like = (_button(ID_LIKE, icons["heart_on"], "Remove from Liked Songs") if state.liked
                else _button(ID_LIKE, icons["heart"], "Like"))
        play = _button(ID_PLAY, icons["pause"], "Pause") if state.playing else _button(ID_PLAY, icons["play"], "Play")
        key = {"all": "repeat_all", "one": "repeat_one"}.get(state.repeat, "repeat_off")
        repeat = _button(ID_REPEAT, icons[key], f"Repeat: {state.repeat}")
        return [like, play, repeat]

    def _send(slot: int, hwnd: int, buttons: list) -> int:
        array = (THUMBBUTTON * len(buttons))(*buttons)
        call = _method(_taskbar["list"], slot, wintypes.HWND, wintypes.UINT, ctypes.POINTER(THUMBBUTTON))
        return call(_taskbar["list"], hwnd, len(buttons), array)

    def add_buttons(hwnd: int, state: State) -> None:
        """Adds the buttons. Raises OSError with the failing step."""
        _ole32.CoInitialize(None)  # already initialised by the window: fine
        obj = ctypes.c_void_p()
        hr = _ole32.CoCreateInstance(ctypes.byref(CLSID_TASKBAR_LIST), None, 1, ctypes.byref(IID_TASKBAR_LIST3), ctypes.byref(obj))
        if hr < 0 or not obj:
            raise OSError(f"CoCreateInstance failed (0x{hr & 0xFFFFFFFF:08X})")
        hr = _method(obj, SLOT_HR_INIT)(obj)
        if hr < 0:
            raise OSError(f"HrInit failed (0x{hr & 0xFFFFFFFF:08X})")
        if _taskbar["icons"] is None:
            names = ("prev", "play", "pause", "next", "heart", "heart_on")
            icons = {n: _make_icon(n) for n in names}
            icons.update(repeat_off=_make_icon("repeat", True), repeat_all=_make_icon("repeat"), repeat_one=_make_icon("repeat_one"))
            _taskbar["icons"] = icons
        _taskbar["list"] = obj
        icons = _taskbar["icons"]
        like, play, repeat = _changing(icons, state)
        buttons = [like, _button(ID_PREV, icons["prev"], "Previous"), play, _button(ID_NEXT, icons["next"], "Next"), repeat]
        hr = _send(SLOT_ADD_BUTTONS, hwnd, buttons)
        if hr < 0:
            raise OSError(f"ThumbBarAddButtons failed (0x{hr & 0xFFFFFFFF:08X})")

    def set_state(hwnd: int, state: State) -> None:
        """Updates the buttons that change: Like, Play/Pause and Repeat."""
        if _taskbar["list"]:
            _send(SLOT_UPDATE_BUTTONS, hwnd, _changing(_taskbar["icons"], state))
