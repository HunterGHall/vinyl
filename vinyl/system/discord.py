"""Discord Rich Presence: shows "Listening to Vinyl" with the song, artist and a progress bar on your Discord profile.

It talks to the Discord desktop app over its local channel (a named pipe on Windows), so nothing is sent to Discord from
here except what appears in the status. It is off unless the user turns it on, and it needs the id of a (free) Discord
application, which also gives the status its name. The page tells us what is playing (POST /api/media/state), as it
does for the Windows media overlay; a worker thread keeps the status in step, at most one update every few seconds
(Discord allows about five per twenty). The album cover has to be a public web address, so it is looked up on Deezer
(the same catalog Discover uses), matched by artist and album or track title, and left out when there is no confident match.

If Discord isn't running the worker keeps retrying quietly; nothing here may ever affect playback."""

import json
import os
import re
import struct
import threading
import time
import uuid

OP_HANDSHAKE, OP_FRAME, OP_CLOSE = 0, 1, 2
MIN_GAP = 4.0  # seconds between updates
RETRY = 15.0  # seconds between tries to reach Discord

_lock = threading.Lock()
_wake = threading.Event()
_thread = None
_want: dict = {"enabled": False, "app_id": "", "song": None}
_state: dict = {"connected": False, "error": ""}
_covers: dict = {}


def valid_id(value) -> bool:
    return isinstance(value, str) and re.fullmatch(r"\d{15,25}", value) is not None


def status() -> dict:
    with _lock:
        return {"enabled": _want["enabled"], "has_id": valid_id(_want["app_id"]), **_state}


def configure(enabled: bool, app_id: str) -> None:
    """The settings changed (or were read at start-up): turn the status on or off, or switch application."""
    global _thread
    with _lock:
        _want.update(enabled=bool(enabled), app_id=app_id or "")
        if enabled and _thread is None:
            _thread = threading.Thread(target=_run, name="discord-presence", daemon=True)
            _thread.start()
    _wake.set()


def update(enabled: bool, app_id: str, song) -> None:
    """What is playing: `song` is None, or a dict with title, artist, album, playing, position and duration."""
    if song:
        song = {**song, "at": time.time()}  # when `position` was true: the worker wakes later and must not reuse the clock
    with _lock:
        _want["song"] = song
    configure(enabled, app_id)


# ---- the wire format: opcode and length, then JSON ----


def _frame(op: int, payload: dict) -> bytes:
    data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return struct.pack("<II", op, len(data)) + data


def _read(pipe):
    head = pipe.read(8)
    if len(head) < 8:
        raise OSError("Discord closed the connection")
    op, size = struct.unpack("<II", head)
    body = pipe.read(size) if size else b""
    return op, (json.loads(body.decode("utf-8", "replace")) if body else {})


PIPE = r"\\?\pipe\discord-ipc-{}"  # Discord listens on the first free one of ten


def _open_pipe():
    for n in range(10):
        try:
            return open(PIPE.format(n), "r+b", buffering=0)
        except OSError:
            continue
    return None


class _Link:
    def __init__(self, pipe, app_id: str):
        self.pipe, self.app_id = pipe, app_id

    def send(self, activity):
        self.pipe.write(_frame(OP_FRAME, {"cmd": "SET_ACTIVITY", "nonce": str(uuid.uuid4()),
                                          "args": {"pid": os.getpid(), "activity": activity}}))
        op, reply = _read(self.pipe)
        if reply.get("evt") == "ERROR":
            raise ValueError((reply.get("data") or {}).get("message") or "Discord refused the status")

    def close(self):
        try:
            self.pipe.close()
        except OSError:
            pass


def _connect(app_id: str):
    """A handshaken link to the Discord app, or None (with `_state['error']` saying why)."""
    pipe = _open_pipe()
    if pipe is None:
        _state.update(connected=False, error="Discord isn't running")
        return None
    try:
        pipe.write(_frame(OP_HANDSHAKE, {"v": 1, "client_id": app_id}))
        op, reply = _read(pipe)
        if op == OP_CLOSE or reply.get("evt") == "ERROR" or reply.get("code"):
            raise ValueError("Discord didn't accept that application ID")
    except (OSError, ValueError) as e:
        try:
            pipe.close()
        except OSError:
            pass
        _state.update(connected=False, error=str(e) if isinstance(e, ValueError) else "Couldn't reach Discord")
        return None
    _state.update(connected=True, error="")
    return _Link(pipe, app_id)


# ---- the status itself ----


def _pad(text: str) -> str:
    text = " ".join(str(text or "").split())[:120]
    return text if len(text) >= 2 else text + "\u200b" * (2 - len(text))  # Discord wants at least two characters


def _name(value: str) -> str:
    return "".join(c for c in (value or "").casefold() if c.isalnum())


def _artwork(album: dict) -> str:
    for field in ("cover_big", "cover_xl", "cover_medium", "cover"):
        url = album.get(field)
        if isinstance(url, str) and url.startswith("https://"):
            return url
    return ""


# Extras that one catalog puts in a title and another leaves out. "Remix", "Live" and "Slowed" are not among them.
_EXTRAS = re.compile(r"\s*[(\[](?:feat\.?|ft\.?|featuring|with|official|from)\b[^)\]]*[)\]]|\s+-\s+(?:from\b.*|(?:\d{4}\s+)?remaster.*)$"
                     r"|\s*[(\[](?:\d{4}\s+)?remaster[^)\]]*[)\]]", re.I)


def _bare(title: str) -> str:
    return _EXTRAS.sub("", title or "").strip()


def _lookup_cover(artist: str, album: str, title: str) -> str:
    from ..base import util
    from ..music import discover

    who, want = _name(artist), _name(album)
    if want:
        q = util.quote_all(f'artist:"{artist}" album:"{album}"')
        for item in discover._data(discover._get(f"/search/album?limit=6&q={q}")):
            if _name((item.get("artist") or {}).get("name")) == who and _name(item.get("title")) == want:
                if url := _artwork(item):
                    return url

    # Singles and compilations often have missing or different album credits.
    # Keep version labels in the title so a remix cannot match the original.
    primary = re.split(r"\s+(?:feat\.?|ft\.?|featuring)\s+|,\s+", artist, maxsplit=1, flags=re.I)[0]
    if not _name(title) or not _name(primary):
        return ""
    q = util.quote_all(f'artist:"{primary}" track:"{title}"')
    fallback = ""
    for item in discover._data(discover._get(f"/search?limit=10&q={q}")):
        by = _name((item.get("artist") or {}).get("name"))
        if by not in (who, _name(primary)) or _name(item.get("title")) != _name(title):
            continue
        record = item.get("album") or {}
        url = _artwork(record)
        if url and _name(record.get("title")) == want:
            return url
        fallback = fallback or url
    if fallback:
        return fallback

    # Deezer's field search misses plenty of songs that its plain search finds.
    lead = re.split(r"\s+&\s+", primary)[0]
    wanted = _name(_bare(title))
    if not wanted:
        return ""
    for item in discover._data(discover._get(f"/search?limit=10&q={util.quote_all(f'{lead} {_bare(title)}')}")):
        by = _name((item.get("artist") or {}).get("name"))
        if by in (who, _name(primary), _name(lead)) and _name(_bare(item.get("title"))) == wanted:
            if url := _artwork(item.get("album") or {}):
                return url
    return ""


def _thumbnail(source: str) -> str:
    """The public thumbnail of the video a song was downloaded from, for songs the catalog doesn't know."""
    match = re.fullmatch(r"yt:([\w-]{11})", source or "")
    return f"https://i.ytimg.com/vi/{match.group(1)}/mqdefault.jpg" if match else ""


def _cover(artist: str, album: str, title: str = "") -> str:
    """Retry transient catalog errors on the next worker interval, even mid-song."""
    if not _name(artist) or not (album or title):
        return ""
    key = (artist.casefold(), album.casefold(), title.casefold())
    expires, url = _covers.get(key, (0, ""))
    if time.monotonic() < expires:
        return url
    from ..music.discover import CatalogError

    try:
        url = _lookup_cover(artist, album, title)
        ttl = 3600 if url else 300
    except (CatalogError, OSError, ValueError, TypeError, AttributeError):
        url, ttl = "", RETRY
    if len(_covers) >= 512:
        _covers.pop(next(iter(_covers)))
    _covers[key] = (time.monotonic() + ttl, url)
    return url


def activity_for(song, now: float):
    """The Rich Presence activity for what is playing, or None (nothing playing: the status is cleared)."""
    if not song or not song.get("playing") or not song.get("title"):
        return None
    start = float(song.get("at") or now) - max(0.0, float(song.get("position") or 0))
    activity = {"type": 2, "details": _pad(song["title"]), "state": _pad(song.get("artist") or "Unknown artist"),
                "timestamps": {"start": int(start)}, "instance": False}
    if (song.get("duration") or 0) > 0:
        activity["timestamps"]["end"] = int(start + float(song["duration"]))
    assets = {}
    cover = song.get("cover_url") or ""
    if cover:
        assets["large_image"] = cover
    if song.get("album"):
        assets["large_text"] = _pad(song["album"])
    if assets:
        activity["assets"] = assets
    return activity


def _run() -> None:
    link, last_key, last_send = None, None, 0.0
    while True:
        _wake.wait(RETRY)
        _wake.clear()
        with _lock:
            want = dict(_want)
        song = dict(want["song"]) if want["song"] else None
        try:
            if not want["enabled"] or not valid_id(want["app_id"]):
                if link is not None:
                    try:
                        link.send(None)
                    except (OSError, ValueError):
                        pass
                    link.close()
                    link = None
                    last_key = None
                _state.update(connected=False, error="" if not want["enabled"] else "Add your Discord application ID")
                continue
            if link is not None and link.app_id != want["app_id"]:
                link.close()
                link, last_key = None, None
            if link is None:
                link = _connect(want["app_id"])
                last_key = None
                if link is None:
                    continue
            if song and song.get("playing") and song.get("title"):
                song["cover_url"] = (_cover(song.get("artist") or "", song.get("album") or "", song["title"])
                                     or _thumbnail(song.get("source")))
            activity = activity_for(song, time.time())
            key = json.dumps(activity, sort_keys=True)
            if key == last_key:
                continue
            gap = MIN_GAP - (time.monotonic() - last_send)
            if gap > 0:
                time.sleep(gap)  # a newer song or seek may arrive meanwhile; take the latest
            # A catalog request can outlast a track change, pause or settings change.
            with _lock:
                if _want != want:
                    _wake.set()
                    continue
            link.send(activity)
            last_key, last_send = key, time.monotonic()
        except ValueError as e:  # Discord refused: probably a bad application ID
            _state.update(connected=False, error=str(e))
            if link:
                link.close()
            link = None
        except OSError:  # Discord was closed
            _state.update(connected=False, error="Discord isn't running")
            if link:
                link.close()
            link = None
