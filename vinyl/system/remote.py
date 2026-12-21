"""The phone remote: scan a QR code with a phone on the same Wi-Fi to control Vinyl and, if you like, to play the music
through the phone.

Vinyl's own server only listens on this computer. Sharing starts a second, small server on the Wi-Fi address that serves
the remote page, library, lyrics, audio and covers, and only to people who have the secret in the web
address (the QR code is that address). The page in the Vinyl window stays in charge of the queue and the playing state:
it pushes that state here, the phone reads it and sends commands back (the window long-polls for them, like media keys).
When the phone plays the sound, it follows the window's position and the window mutes itself.

Nothing is stored: each time sharing starts there is a new secret, and stopping sharing closes the server."""

import os
import secrets
import socket
import threading
import time

PHONE_TIMEOUT = 10.0  # a phone that hasn't asked for the state for this long is gone
COMMANDS = {"play", "pause", "toggle", "next", "prev", "seek", "shuffle", "repeat", "jump", "like", "select", "lyrics-updated"}

_lock = threading.Lock()
_signal = threading.Condition(_lock)
_server = None
_token = ""
_np: dict = {}
_stamp = 0.0
_revision = 0
_cmds: list = []
_phones: dict = {}  # phone id -> (last seen, is it playing the sound)
_version = 0  # bumped when a command arrives or who is connected changes, so the window's poll returns


def lan_ip() -> str:
    """This computer's address on the local network (the route a packet to the internet would take; nothing is sent)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return "127.0.0.1"


def enabled() -> bool:
    return _server is not None


def token_ok(value: str) -> bool:
    return bool(_token) and secrets.compare_digest(value.encode(), _token.encode())


def url() -> str:
    if _server is None:
        return ""
    return f"http://{lan_ip()}:{_server.server_address[1]}/r/{_token}/"


def start(make_server) -> str:
    """Starts sharing (or returns the address if it already is). `make_server` builds the Wi-Fi server for a port."""
    global _server, _token
    with _lock:
        if _server is None:
            _token = secrets.token_urlsafe(16)
            _server = make_server(os.environ.get("VINYL_REMOTE_HOST", "0.0.0.0"), 0)  # (the variable is for testing on one machine)
            threading.Thread(target=_server.serve_forever, name="phone-remote", daemon=True).start()
            _phones.clear()
            _cmds.clear()
    return url()


def stop() -> None:
    global _server, _token, _version, _np
    with _lock:
        server, _server, _token = _server, None, ""
        _phones.clear()
        _cmds.clear()
        _np = {}
        _version += 1
        _signal.notify_all()
    if server is not None:
        threading.Thread(target=server.shutdown, daemon=True).start()
        server.server_close()


def _live(now: float) -> dict:
    return {k: v for k, v in _phones.items() if now - v[0] < PHONE_TIMEOUT}


def _summary(now: float) -> dict:
    live = _live(now)
    return {"enabled": _server is not None, "phones": len(live), "output": any(v[1] for v in live.values())}


def status() -> dict:
    with _lock:
        return {**_summary(time.monotonic()), "url": url()}


# ---- the window -> phones ----


def push_state(state: dict) -> dict:
    """The window says what is playing. Returns who is connected, so it knows whether to stay quiet."""
    global _np, _stamp, _revision
    with _lock:
        _np, _stamp = state, time.monotonic()
        _revision += 1
        _signal.notify_all()
        return _summary(_stamp)


def current_track():
    with _lock:
        return _np.get("id")


def phone_state(phone: str, plays_sound: bool, seen=None) -> dict:
    """What a phone sees: the window's state, with the position brought up to date."""
    global _version
    now = time.monotonic()
    with _lock:
        before = _summary(now)
        _phones[phone] = (now, bool(plays_sound))
        after = _summary(now)
        if before != after:
            _version += 1
            _signal.notify_all()
        # Wake on playback changes, with a heartbeat well inside PHONE_TIMEOUT.
        session = _token
        if seen == _revision and before == after:
            _signal.wait_for(lambda: _revision != seen or session != _token, timeout=3)
        if session != _token:
            return {}
        elapsed = time.monotonic() - now
        now += elapsed
        state = dict(_np, revision=_revision, waited=elapsed)
        if state and state.get("playing"):
            state["position"] = min(float(state.get("duration") or 1e9), float(state.get("position") or 0) + now - _stamp)
        state["age"] = round(now - _stamp, 2) if _stamp else None
        return state


def send_command(cmd: dict) -> bool:
    global _version
    if cmd.get("cmd") not in COMMANDS:
        return False
    with _lock:
        if len(_cmds) < 50:
            _cmds.append(cmd)
        _version += 1
        _signal.notify_all()
    return True


def wait_commands(seen: int, timeout: float) -> dict:
    """The window's long poll: returns when a command arrives or who is connected changes (or after `timeout`)."""
    deadline = time.monotonic() + timeout
    with _signal:
        first = _summary(time.monotonic())
        while _version == seen and not _cmds:
            left = deadline - time.monotonic()
            if left <= 0:
                break
            _signal.wait(min(left, 1.0))  # also wakes now and then to notice a phone that went away
            if _summary(time.monotonic()) != first:
                break
        cmds = list(_cmds)
        _cmds.clear()
        return {"cmds": cmds, "version": _version, **_summary(time.monotonic())}
