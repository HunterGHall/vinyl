"""Keyboard media keys (play/pause, next, previous, stop), even while Vinyl is in the background.
A thread registers them as system-wide hotkeys and queues the presses; the page long-polls
/api/media/poll and acts on them. Only the desktop window does this: in a browser the page gets
the keys through the browser's own media-session support."""

import sys
import threading

_queue: list = []
_signal = threading.Condition()
_enabled = threading.Event()

WM_HOTKEY = 0x0312
MOD_NOREPEAT = 0x4000
KEYS = {1: (0xB3, "play_pause"), 2: (0xB0, "next"), 3: (0xB1, "prev"), 4: (0xB2, "stop")}


def enabled() -> bool:
    return _enabled.is_set()


def enable() -> None:
    """Another source of key presses (the media overlay) is feeding the queue, so the page should poll."""
    _enabled.set()


def push(key: str) -> None:
    _push(key)


def _push(key: str) -> None:
    with _signal:
        _queue.append(key)
        _signal.notify_all()


def wait(timeout: float) -> list:
    """Waits up to `timeout` seconds for key presses and returns (and clears) the ones that arrived."""
    with _signal:
        if not _queue:
            _signal.wait(timeout)
        keys = list(_queue)
        _queue.clear()
    return keys


def start() -> None:
    if sys.platform != "win32":
        return

    def pump():
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        # A hotkey belongs to the thread that registered it, and that thread must pump messages.
        registered = [bool(user32.RegisterHotKey(None, ident, MOD_NOREPEAT, vk)) for ident, (vk, _) in KEYS.items()]
        if not any(registered):
            return  # another app owns the media keys; the browser's media session still works
        _enabled.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam in KEYS:
                _push(KEYS[msg.wParam][1])

    threading.Thread(target=pump, daemon=True).start()
