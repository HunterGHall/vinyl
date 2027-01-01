"""Every route the page uses, and the server that runs them."""

import gzip
import hashlib
import json
import math
import os
import shutil
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .. import library
from ..base import qr, store, util
from ..base.store import lock, paths
from ..library import importer, tools
from ..music import aisync, crossfade, discover, download, lyrics
from ..system import control, deps, discord, mediakeys, opener, remote, smtc, update

MAX_BODY = 10_000_000

CACHE_FOREVER = "public, max-age=31536000, immutable"  # cover URLs carry ?v=<modified time>
CACHE_REVALIDATE = "no-cache"
CACHE_NEVER = "no-store, must-revalidate"

MIME = {
    ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json", ".map": "application/json", ".svg": "image/svg+xml",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
    ".webp": "image/webp", ".ico": "image/x-icon", ".woff2": "font/woff2", ".woff": "font/woff",
    ".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".flac": "audio/flac",
    ".ogg": "audio/ogg", ".opus": "audio/ogg", ".aac": "audio/aac",
}


def mime_for(path) -> str:
    return MIME.get(Path(path).suffix.lower(), "application/octet-stream")


# ---------------- responses ----------------


class Response:
    def __init__(self, status=200, body=b"", headers=None, file=None, start=0, length=None):
        self.status = status
        self.body = body
        self.headers = headers or {}
        self.file, self.start = file, start  # a file to stream instead of `body`
        self.length = len(body) if length is None else length


def json_response(status: int, value) -> Response:
    return Response(status, store.dumps(value, pretty=False).encode("utf-8"), {"Content-Type": "application/json"})


def ok(value) -> Response:
    return json_response(200, value)


def empty(status: int = 204) -> Response:
    return Response(status, b"", {"Content-Type": "text/plain"})


def err(status: int, message: str) -> Response:
    return json_response(status, {"error": message})


def not_found() -> Response:
    return err(404, "Not found")


def parse_range(header: str, length: int):
    """`bytes=START-END` / `bytes=START-` / `bytes=-N` against a file length, or None."""
    if not header.strip().startswith("bytes="):
        return None
    a, sep, b = header.strip()[6:].split(",")[0].strip().partition("-")
    if not sep:
        return None
    try:
        if not a:
            start, end = max(length - int(b), 0), length - 1
        else:
            start, end = int(a), (min(int(b), length - 1) if b else length - 1)
    except ValueError:
        return None
    return (start, end) if 0 <= start <= end and start < length else None


def serve_file(path: Path, range_header, cache: str) -> Response:
    """Serves a file, honouring Range requests (needed for seeking in audio)."""
    try:
        if not path.is_file():
            return not_found()
        length = path.stat().st_size
    except OSError:
        return not_found()
    headers = {"Content-Type": mime_for(path), "Accept-Ranges": "bytes", "Cache-Control": cache}
    status, start, count = 200, 0, length
    if range_header:
        found = parse_range(range_header, length)
        if not found:
            return Response(416, headers={"Content-Range": f"bytes */{length}"})
        start, end = found
        headers["Content-Range"] = f"bytes {start}-{end}/{length}"
        status, count = 206, end - start + 1
    return Response(status, headers=headers, file=path, start=start, length=count)


def under(root: Path, segments: list):
    """A file under `root` named by URL path segments; None if it would escape `root`."""
    path = root
    for s in segments:
        if not s or s in (".", "..") or any(c in s for c in "\\:\0"):
            return None
        path = path / s
    return path


# ---------------- the frontend ----------------

# The desktop window: the page draws its own title bar when `window.ipc` exists, and posts
# messages through it. pywebview offers `pywebview.api` instead, a little later, so this stands in.
SHELL_SHIM = """<script>
if (!window.ipc) {
  const queue = [];
  const send = m => window.pywebview && window.pywebview.api ? window.pywebview.api.post(m) : queue.push(m);
  window.ipc = { postMessage: send };
  addEventListener('pywebviewready', () => queue.splice(0).forEach(send));
}
</script>
"""

desktop_mode = False  # set by the desktop window


def bundled_static() -> Path:
    """static/ inside the packaged app, or in the checkout."""
    root = getattr(sys, "_MEIPASS", None)
    return Path(root) / "static" if root else Path(__file__).resolve().parents[2] / "static"


def static_response(rel: str, if_none_match) -> Response:
    """A frontend file: the copy shipped with the app, or (when MUSIC_DEV_STATIC is set)
    straight from static/ in MUSIC_HOME so edits show on reload."""
    dev = os.environ.get("MUSIC_DEV_STATIC") is not None
    path = under(paths().static_dir if dev else bundled_static(), rel.split("/"))
    if path is None or not path.is_file():
        return not_found()
    data = path.read_bytes()
    if desktop_mode and rel == "index.html":
        data = data.replace(b"<script", SHELL_SHIM.encode() + b"<script", 1)
    if dev:
        return Response(200, data, {"Content-Type": mime_for(path), "Cache-Control": CACHE_NEVER})
    etag = f'"{hashlib.sha1(data).hexdigest()[:20]}"'
    if if_none_match == etag:
        return Response(304, headers={"ETag": etag})
    return Response(200, gzip.compress(data, 6), {
        "Content-Type": mime_for(path), "Content-Encoding": "gzip", "ETag": etag, "Cache-Control": "no-cache",
    })


# ---------------- request helpers ----------------


class Request:
    def __init__(self, method, path, query, headers, body):
        self.method, self.path, self.query, self.headers, self.body = method, path, query, headers, body

    def param(self, key: str):
        """The raw (still encoded) value of a query parameter, or None."""
        for pair in self.query.split("&"):
            name, sep, value = pair.partition("=")
            if sep and name == key:
                return value
        return None

    def text_param(self, key: str) -> str:
        return util.unquote((self.param(key) or "").replace("+", " "))

    def obj(self) -> dict:
        try:
            value = json.loads(self.body)
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {}


def str_list(value):
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else None


def _str(value) -> str:
    return value if isinstance(value, str) else ""


def _int(value: str, default: int) -> int:
    return int(value) if value.isdigit() else default


def _number(value):
    """A finite number from a JSON number or a numeric string, else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        n = float(value)
    except ValueError:
        return None
    return n if math.isfinite(n) else None


# ---------------- handlers ----------------


def edit_track_meta(track_id: str, body: dict) -> Response:
    path = library.safe_track_path(track_id)
    if path is None or not path.is_file():
        return not_found()
    if body.get("reset") is True or (isinstance(body.get("reset"), int) and body["reset"] != 0):
        library.set_meta_entry(track_id, None)
    else:
        title, artist, album = (_str(body.get(k)).strip()[:200] for k in ("title", "artist", "album"))
        if not title:
            return err(400, "Title required")
        library.set_meta_entry(track_id, {"title": title, "artist": artist, "album": album, "album_checked": True})
    library.invalidate_library_cache()
    return ok(library.track_to_dict(path, library.load_stats(), library.load_loudness(), library.load_meta()))


def batch_meta(body: dict) -> Response:
    items = body.get("items")
    if not isinstance(items, list) or not items:
        return err(400, "items required")
    updated = []
    for item in (i for i in items if isinstance(i, dict)):
        path = library.safe_track_path(_str(item.get("id")))
        title = _str(item.get("title")).strip()[:200]
        if path is None or not path.is_file() or not title:
            continue
        library.set_meta_entry(path.name, {"title": title, "artist": _str(item.get("artist")).strip()[:200]})
        updated.append(path)
    library.invalidate_library_cache()
    stats, loudness, meta = library.load_stats(), library.load_loudness(), library.load_meta()
    return ok({"tracks": [library.track_to_dict(t, stats, loudness, meta) for t in updated]})


def delete_all_tracks() -> Response:
    """Deletes every song file (and cover) and everything that referred to them. Playlists are
    kept, empty."""
    deleted = 0
    for path in library.find_track_paths():
        try:
            path.unlink()
        except OSError:
            continue
        deleted += 1
        library.cover_path_for(path).unlink(missing_ok=True)
    with lock():
        playlists = library.load_playlists()
        for playlist in playlists:
            playlist["track_ids"] = []
        library.save_playlists(playlists)
        library.clear_history()
    library.clear_likes()
    library.clear_sources()
    library.save_meta({})
    library.clear_stats()
    library.clear_loudness()
    shutil.rmtree(paths().lyrics, ignore_errors=True)
    library.invalidate_library_cache()
    return ok({"deleted": deleted})


def track_lyrics(track_id: str, refresh: bool) -> Response:
    path = library.safe_track_path(track_id)
    if path is None or not path.is_file():
        return not_found()
    if not library.lyrics_enabled():
        return ok({"status": "disabled"})
    try:
        return ok(aisync.apply(path, lyrics.lyrics_for(path, refresh)))
    except Exception as e:  # offline or the service is down: report it, don't cache the failure
        store.info(f"Lyrics lookup failed for {track_id}: {e}")
        return ok({"status": "error", "message": "Couldn't reach the lyrics service."})


def lyrics_offset(track_id: str, body: dict) -> Response:
    path = library.safe_track_path(track_id)
    if path is None or not path.is_file():
        return not_found()
    offset = _number(body.get("offset"))
    if offset is None:
        return err(400, "offset required")
    offset = round(max(-30.0, min(offset, 30.0)), 2)
    try:
        lyrics.save_offset(track_id, offset)
    except (LookupError, OSError) as e:
        return err(404, str(e))
    return ok({"offset": offset})


def update_settings(body: dict) -> Response:
    with lock():
        s = library.load_settings()
        for key in ("normalize_volume", "lyrics_enabled", "ai_sync", "discord_presence"):
            if isinstance(body.get(key), bool):
                s[key] = body[key]
        app_id = str(body.get("discord_app_id", s["discord_app_id"])).strip()
        if app_id == "" or discord.valid_id(app_id):
            s["discord_app_id"] = app_id
        if body.get("transition_mode") in library.TRANSITION_MODES:
            s["transition_mode"] = body["transition_mode"]
        seconds = _number(body.get("crossfade_seconds"))
        if seconds is not None and 1 <= seconds <= 12:
            s["crossfade_seconds"] = seconds
        library.save_settings(s)
    discord.configure(s["discord_presence"], s["discord_app_id"])
    return ok(s)


# ---- playlists ----


def playlist_cover_path(pid: str) -> Path:
    return paths().playlist_covers / f"{pid}.jpg"


def playlist_original_path(pid: str) -> Path:
    return paths().playlist_covers / f"{pid}.orig.jpg"


def remove_playlist_pictures(pid: str) -> None:
    for path in (playlist_cover_path(pid), playlist_original_path(pid)):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


def playlist_public(playlist: dict) -> dict:
    """A playlist as the client sees it, with the URLs of its custom cover when it has one."""
    out = dict(playlist)
    out["description"] = _str(playlist.get("description"))
    out["pinned"] = playlist.get("pinned") is True
    pid = _str(playlist.get("id"))

    def url(file: Path):
        if not file.is_file():
            return None
        return f"/playlist-covers/{file.name}?v={int((library.mtime(file) or 0) * 1000)}"

    out["cover"] = url(playlist_cover_path(pid))
    out["cover_original"] = url(playlist_original_path(pid)) if out["cover"] else None
    return out


def reorder_playlists(body: dict) -> Response:
    with lock():
        playlists = library.load_playlists()
        by_id = {p.get("id"): p for p in playlists}
        ids = str_list(body.get("ids")) or []
        if not isinstance(body.get("ids"), list) or len(body["ids"]) != len(ids) or sorted(ids) != sorted(str(i) for i in by_id):
            return err(400, "ids must list every playlist exactly once")
        library.save_playlists([by_id[i] for i in ids])
    return empty()


def update_playlist(pid: str, body: dict) -> Response:
    if not any(k in body for k in ("name", "description", "pinned")):
        return err(400, "Name required")
    name = None
    if "name" in body:
        name = (body["name"] if isinstance(body["name"], str) else json.dumps(body["name"])).strip()[:120]
        if not name:
            return err(400, "Name required")
    with lock():
        playlists = library.load_playlists()
        playlist = library.find_playlist(playlists, pid)
        if playlist is None:
            return not_found()
        if name is not None:
            playlist["name"] = name
        if "description" in body:
            d = body["description"]
            playlist["description"] = (d if isinstance(d, str) else json.dumps(d)).strip()[:500]
        if isinstance(body.get("pinned"), bool):
            playlist["pinned"] = body["pinned"]
        out = playlist_public(playlist)
        library.save_playlists(playlists)
    return ok(out)


def set_playlist_picture(pid: str, data: bytes, file: Path) -> Response:
    """Sets a custom cover from the request body (a JPEG the client has already shrunk)."""
    if not data.startswith(b"\xff\xd8\xff"):
        return err(400, "A JPEG image is required")
    if len(data) > 3_000_000:
        return err(413, "Image too large")
    with lock():
        playlist = library.find_playlist(library.load_playlists(), pid)
        if playlist is None:
            return not_found()
        paths().playlist_covers.mkdir(parents=True, exist_ok=True)
        try:
            file.write_bytes(data)
        except OSError as e:
            return err(500, str(e))
        return ok(playlist_public(playlist))


class Refused(Exception):
    pass


def edit_playlist(pid: str, change) -> Response:
    """Applies `change` to one playlist under the lock, saves it, and returns it."""
    with lock():
        playlists = library.load_playlists()
        playlist = library.find_playlist(playlists, pid)
        if playlist is None:
            return not_found()
        try:
            change(playlist)
        except Refused as e:
            return err(400, str(e))
        out = dict(playlist)
        library.save_playlists(playlists)
    return ok(out)


def add_to_playlist(pid: str, body: dict) -> Response:
    def change(playlist):
        if "track_ids" in body:
            ids = str_list(body["track_ids"])
        else:
            ids = [body["track_id"]] if _str(body.get("track_id")) else None
        if not ids:
            raise Refused("track_id required")
        playlist["track_ids"] = list(dict.fromkeys(library.track_ids_of(playlist) + ids))

    return edit_playlist(pid, change)


def reorder_tracks(pid: str, body: dict) -> Response:
    def change(playlist):
        ids = str_list(body.get("track_ids"))
        if ids is None:
            raise Refused("track_ids required")
        # must be a pure reordering - never add or drop tracks
        if sorted(ids) != sorted(library.track_ids_of(playlist)):
            raise Refused("track_ids must match the playlist's tracks")
        playlist["track_ids"] = ids

    return edit_playlist(pid, change)


def remove_tracks(pid: str, drop) -> Response:
    def change(playlist):
        if not drop:
            raise Refused("track_ids required")
        gone = set(drop)
        playlist["track_ids"] = [t for t in library.track_ids_of(playlist) if t not in gone]

    return edit_playlist(pid, change)


def start_download(body: dict) -> Response:
    mode = _str(body.get("mode")) or "track"
    if mode == "catalog":
        item = body.get("catalog")
        if not isinstance(item, dict):
            return err(400, "catalog song required")
        return json_response(202, {"job_id": download.start_catalog(item)})
    url = _str(body.get("url")).strip()
    if not url:
        return err(400, "URL required")
    return json_response(202, {"job_id": download.start(url, mode, body.get("as_playlist") is not False)})


def search(req: Request) -> Response:
    q = req.text_param("q").strip()[:120]
    if not q:
        return err(400, "Enter a song or artist to search for")
    find = download.search_youtube if req.param("source") == "youtube" else download.search_catalog
    try:
        return ok({"results": find(q)})
    except download.DownloadFailed as e:
        return err(502, str(e))


def discovery(what: str, req: Request) -> Response:
    number = req.text_param
    try:
        if what == "similar":
            return ok(discover.similar(req.text_param("artist").strip()[:80], _int(number("n"), 6), _int(number("per"), 2)))
        if what == "artist":
            return ok(discover.artist(_int(number("id"), 0)))
        if what == "album":
            return ok(discover.album(req.text_param("artist")[:80], req.text_param("name")[:120]))
        if what == "profile":
            return ok(discover.profile(req.text_param("artist")[:80]))
        if what == "genres":
            return ok(discover.genres())
        if what == "genre":
            return ok(discover.genre(_int(number("id"), 0)))
    except discover.CatalogError as e:
        return err(502, str(e))
    return not_found()


def attempt(status: int, action, *args) -> Response:
    try:
        return ok(action(*args))
    except update.UpdateError as e:
        return err(status, str(e))


def open_request(action, value: str) -> Response:
    try:
        action(value)
    except ValueError as e:
        return err(400, str(e))
    return empty()


# ---------------- the router ----------------


def route(req: Request) -> Response:
    p = paths()
    segments = req.path.lstrip("/").split("/")
    match (req.method, segments):
        # ---- static + media ----
        case ("GET", [""]):
            return static_response("index.html", req.headers.get("If-None-Match"))
        case ("GET", ["covers" | "playlist-covers" as kind, *rest]):
            file = under(p.covers if kind == "covers" else p.playlist_covers, rest)
            return serve_file(file, None, CACHE_FOREVER) if file else not_found()
        case ("GET", ["audio", name]):
            file = library.safe_track_path(name)
            return serve_file(file, req.headers.get("Range"), CACHE_REVALIDATE) if file else not_found()

        # ---- library ----
        case ("GET", ["api", "library", "sig"]):
            return ok({"sig": library.library_sig()})
        case ("GET", ["api", "library"]):
            etag = f'"{library.library_sig()}"'
            if req.headers.get("If-None-Match") == etag:
                return Response(304, headers={"ETag": etag, "Cache-Control": "no-cache"})
            return Response(200, library.library_json(), {
                "Content-Type": "application/json",
                "ETag": etag,
                "Cache-Control": "no-cache",
            })
        case ("PATCH", ["api", "tracks", track_id, "meta"]):
            return edit_track_meta(track_id, req.obj())
        case ("GET", ["api", "tracks", track_id, "crossfade", level, side]):
            if level not in crossfade.LEVELS or side not in ("intro", "outro"):
                return err(400, "Unknown crossfade profile")
            file = library.safe_track_path(track_id)
            return ok(crossfade.profile(file, level, side)) if file and file.is_file() else not_found()
        case ("GET", ["api", "tracks", track_id, "loudness"]):
            file = library.safe_track_path(track_id)
            return ok({"gain_db": library.ensure_loudness(file)}) if file and file.is_file() else not_found()
        case ("POST", ["api", "tracks", track_id, "play"]):
            return ok({"plays": library.record_play(track_id)})
        case ("DELETE", ["api", "tracks"]):
            return delete_all_tracks()
        case ("POST", ["api", "tracks", "batch-delete"]):
            ids = str_list(req.obj().get("track_ids"))
            return ok({"deleted": library.delete_tracks(ids)}) if ids else err(400, "track_ids required")
        case ("POST", ["api", "tracks", "batch-meta"]):
            return batch_meta(req.obj())
        case ("DELETE", ["api", "tracks", *rest]):
            track_id = "/".join(rest)
            library.delete_tracks([track_id])
            left = library.safe_track_path(track_id)
            if left is not None and left.is_file():
                return err(409, "Couldn't delete the file. Another program may be using it.")
            return empty()
        case ("POST", ["api", "data", "refresh"]):
            with lock():
                return ok({"files": store.reformat_json_dir(p.data)})

        # ---- likes + history ----
        case ("GET", ["api", "likes"]):
            return ok(library.load_likes())
        case ("PUT", ["api", "likes", track_id]):
            file = library.safe_track_path(track_id)
            return ok({"liked": library.set_liked(track_id, True)}) if file and file.is_file() else not_found()
        case ("DELETE", ["api", "likes", track_id]):
            return ok({"liked": library.set_liked(track_id, False)})
        case ("GET", ["api", "history"]):
            return ok(library.load_history())
        case ("DELETE", ["api", "history"]):  # reset what the recommendations learn from
            with lock():
                library.clear_history()
            library.clear_likes()
            library.clear_stats()
            return empty()

        # ---- lyrics ----
        case ("POST", ["api", "tracks", track_id, "lyrics", "offset"]):
            return lyrics_offset(track_id, req.obj())
        case ("GET", ["api", "tracks", track_id, "lyrics"]):
            return track_lyrics(track_id, req.param("refresh") == "1")

        case ("GET", ["api", "aisync"]):
            return ok(aisync.status())
        case ("POST", ["api", "tracks", track_id, "aisync"]):
            file = library.safe_track_path(track_id)
            if not file or not file.is_file():
                return not_found()
            return ok({"started": True}) if aisync.enqueue(file.name) else err(400, "AI lyric sync is off")
        case ("POST", ["api", "aisync", "quality"]):
            try:
                result = aisync.set_quality(_str(req.obj().get("level")))
            except ValueError as e:
                return err(400, str(e))
            return json_response(202 if result == "downloading" else 200, {"result": result})
        case ("POST", ["api", "aisync", "retime"]):
            return ok({"queued": aisync.enqueue_retime()})
        case ("POST", ["api", "aisync", "words"]):
            return ok({"queued": aisync.enqueue_words()})
        case ("POST", ["api", "aisync", "install"]):
            return json_response(202, {"started": aisync.install()})

        # ---- duplicates / names ----
        case ("GET", ["api", "duplicates"]):
            groups = tools.find_duplicate_groups()
            return ok({"groups": groups, "extra_files": sum(len(g["files"]) - 1 for g in groups)})
        case ("POST", ["api", "duplicates", "merge"]):
            groups = req.obj().get("groups")
            if not isinstance(groups, list) or not groups:
                return err(400, "groups required")
            removed, deleted = tools.merge_duplicates(groups)
            return ok({"removed": removed, "deleted": deleted})
        case ("POST", ["api", "fix-names", "scan"]):
            return json_response(202, {"job_id": tools.start_name_scan()})
        case ("GET", ["api", "fix-names" | "download", job_id]):
            job = download.lookup(job_id)
            return ok(job.snapshot()) if job else not_found()

        # ---- player state + settings ----
        case ("GET", ["api", "state"]):
            return ok(store.read_obj(p.player_state))
        case ("POST", ["api", "state"]):
            if len(req.body) > 2_000_000:
                return err(413, "Too large")
            try:
                value = json.loads(req.body)
            except ValueError:
                value = None
            if not isinstance(value, dict):
                return err(400, "Object required")
            store.write_json(p.player_state, value, pretty=True, backup=False)
            return empty()
        case ("GET", ["api", "settings"]):
            return ok(library.load_settings())
        case ("POST", ["api", "settings"]):
            return update_settings(req.obj())

        # ---- playlists ----
        case ("GET", ["api", "playlists"]):
            with lock():
                return ok([playlist_public(pl) for pl in library.load_playlists()])
        case ("PUT", ["api", "playlists", "order"]):
            return reorder_playlists(req.obj())
        case ("POST", ["api", "playlists"]):
            name = _str(req.obj().get("name")).strip()
            return json_response(201, library.create_playlist_record(name)) if name else err(400, "Name required")
        case ("DELETE", ["api", "playlists"]):
            with lock():
                library.save_playlists([])
            shutil.rmtree(p.playlist_covers, ignore_errors=True)
            return empty()
        case ("PATCH", ["api", "playlists", pid]):
            return update_playlist(pid, req.obj())
        case ("POST", ["api", "playlists", pid, "cover"]):
            return set_playlist_picture(pid, req.body, playlist_cover_path(pid))
        case ("POST", ["api", "playlists", pid, "cover", "original"]):  # the uncropped picture
            return set_playlist_picture(pid, req.body, playlist_original_path(pid))
        case ("DELETE", ["api", "playlists", pid, "cover"]):
            with lock():
                if library.find_playlist(library.load_playlists(), pid) is None:
                    return not_found()
                remove_playlist_pictures(pid)
            return empty()
        case ("DELETE", ["api", "playlists", pid]):
            with lock():
                playlists = library.load_playlists()
                remaining = [pl for pl in playlists if pl.get("id") != pid]
                if len(remaining) == len(playlists):
                    return not_found()
                library.save_playlists(remaining)
                remove_playlist_pictures(pid)
            return empty()
        case ("PUT", ["api", "playlists", pid, "order"]):
            return reorder_tracks(pid, req.obj())
        case ("POST", ["api", "playlists", pid, "tracks", "batch-remove"]):
            return remove_tracks(pid, str_list(req.obj().get("track_ids")))
        case ("POST", ["api", "playlists", pid, "tracks"]):
            return add_to_playlist(pid, req.obj())
        case ("DELETE", ["api", "playlists", pid, "tracks", *rest]):
            return remove_tracks(pid, ["/".join(rest)])

        # ---- downloads + search ----
        case ("POST", ["api", "download"]):
            return start_download(req.obj())
        case ("GET", ["api", "search"]):
            return search(req)

        # ---- control by other programs on this computer ----
        case ("POST", ["api", "control"]):
            state = control.send(req.obj())
            return ok(state) if state is not None else err(409, "The Vinyl window isn't answering")
        case ("GET", ["api", "control", "poll"]):
            return ok({"commands": control.take(20)})
        case ("POST", ["api", "control", "result"]):
            body = req.obj()
            control.answer(body.get("n"), body.get("state"))
            return empty()

        # ---- this computer ----
        case ("GET", ["api", "media", "poll"]):  # long-poll for media key presses
            if not mediakeys.enabled():
                return ok({"enabled": False, "keys": []})
            return ok({"enabled": True, "keys": mediakeys.wait(20)})
        case ("POST", ["api", "media", "state"]):  # what is playing, for the Windows media overlay
            b = req.obj()
            smtc.update(str(b.get("title") or "")[:200], str(b.get("artist") or "")[:200], str(b.get("album") or "")[:200],
                        str(b.get("cover") or "")[:500], bool(b.get("playing")), float(_number(b.get("position")) or 0), float(_number(b.get("duration")) or 0))
            settings = library.load_settings()
            discord.update(settings["discord_presence"], settings["discord_app_id"], {
                "title": str(b.get("title") or "")[:200], "artist": str(b.get("artist") or "")[:200], "album": str(b.get("album") or "")[:200],
                "playing": bool(b.get("playing")), "position": float(_number(b.get("position")) or 0), "duration": float(_number(b.get("duration")) or 0),
                "source": library.source_of(str(b.get("id") or ""))})
            return ok({"enabled": smtc.enabled()})
        # ---- the phone remote (this computer's window only) ----
        case ("GET", ["api", "remote"]):
            return ok(remote.status())
        case ("POST", ["api", "remote"]):
            if req.obj().get("enabled") is True:
                remote.start(make_remote_server)
            else:
                remote.stop()
            return ok(remote.status())
        case ("POST", ["api", "remote", "reset"]):  # a new secret: phones that had the old one are out
            remote.stop()
            remote.start(make_remote_server)
            return ok(remote.status())
        case ("GET", ["api", "remote", "qr.svg"]):
            address = remote.url()
            if not address:
                return not_found()
            return Response(200, qr.svg(address).encode(), {"Content-Type": "image/svg+xml", "Cache-Control": "no-store"})
        case ("POST", ["api", "remote", "state"]):
            return ok(remote.push_state(req.obj()))
        case ("GET", ["api", "remote", "poll"]):
            seen = _number(req.param("v"))
            return ok(remote.wait_commands(int(seen) if seen is not None else -1, 20))
        case ("GET", ["api", "discord"]):
            settings = library.load_settings()
            discord.configure(settings["discord_presence"], settings["discord_app_id"])
            time.sleep(0.4)  # a moment for the worker to try Discord, so the answer is current
            return ok(discord.status())
        case ("GET", ["api", "deps"]):
            return ok(deps.status())
        case ("POST", ["api", "deps", "install"]):
            return json_response(202, {"started": deps.install()})
        case ("GET", ["api", "update"]):
            return attempt(502, update.check)
        case ("GET", ["api", "update", "status"]):
            return ok(update.status())
        case ("GET", ["api", "update", "notes"]):
            return attempt(502, update.current_notes)
        case ("POST", ["api", "update", "install"]):
            return json_response(202, {"started": update.install()})
        case ("POST", ["api", "open"]):
            return open_request(opener.open_url, _str(req.obj().get("url")))
        case ("POST", ["api", "open-folder"]):
            return open_request(opener.open_folder, _str(req.obj().get("which")))

        # ---- discovery (Deezer) ----
        case ("GET", ["api", "discover", what]):
            return discovery(what, req)

        # ---- anything else: the frontend's static files ----
        case ("GET", rest):
            return static_response("/".join(rest), req.headers.get("If-None-Match"))
    return not_found()


# ---------------- server ----------------


def from_this_app(headers) -> bool:
    """False for requests made by other websites. Any page open in a browser can send requests to
    127.0.0.1, but the browser labels them with that page's Origin, or with its host name if it
    pointed its own domain here. Programs that aren't browsers send no Origin."""
    host = headers.get("Host") or ""
    if host.rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):
        return False
    origin = headers.get("Origin")
    return origin is None or origin == f"http://{host}"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 120
    uploads = True  # the phone remote's server takes no uploads
    local_only = True  # the phone remote is reached over Wi-Fi, and has its secret instead
    router = staticmethod(route)

    def log_message(self, *args):  # requests are not logged
        pass

    def _body_chunks(self, remaining: list):
        while remaining[0] > 0:
            chunk = self.rfile.read(min(remaining[0], 1 << 20))
            if not chunk:
                raise OSError("Upload failed: the connection closed early")
            remaining[0] -= len(chunk)
            yield chunk

    def _handle(self):
        raw_path, _, query = self.path.partition("?")
        path = util.unquote(raw_path)
        try:
            length = max(int(self.headers.get("Content-Length") or 0), 0)
        except ValueError:
            length = 0
        if self.local_only and not from_this_app(self.headers):
            self.close_connection = True  # the body was never read
            self._send(err(403, "Refused: this request came from another website"))
            return
        try:
            if self.command == "POST" and path == "/api/upload" and self.uploads:
                # a song from the user's computer can be large: stream it to disk
                remaining = [length]
                name = util.unquote(Request("POST", path, query, self.headers, b"").param("name") or "")
                try:
                    response = ok(importer.receive(name, self._body_chunks(remaining)))
                except importer.ImportFailed as e:
                    response = err(400, str(e))
                if remaining[0]:
                    self.close_connection = True  # the rest of the body was never read
            else:
                body = self.rfile.read(min(length, MAX_BODY)) if length else b""
                if length > MAX_BODY:
                    self.close_connection = True
                response = self.router(Request(self.command, path, query, self.headers, body))
        except Exception as e:  # one bad request must not take the app down
            store.error(f"Handler failed for {path}: {type(e).__name__}: {e}")
            self.close_connection = True
            response = err(500, "Internal error")
        self._send(response)

    GZIP_MIN_BYTES = 1024
    GZIP_TYPES = ("text/", "application/json")

    def _should_gzip(self, response: Response) -> bool:
        if response.file is not None or response.status in (204, 304):
            return False
        if "Content-Encoding" in response.headers:
            return False  # e.g. the static files, which are gzipped at compose time
        if response.length < self.GZIP_MIN_BYTES:
            return False
        ct = response.headers.get("Content-Type", "")
        if not any(ct.startswith(prefix) for prefix in self.GZIP_TYPES):
            return False
        return "gzip" in (self.headers.get("Accept-Encoding") or "").lower()

    def _send(self, response: Response):
        try:
            if self._should_gzip(response):
                body = gzip.compress(response.body, 6)
                response.body = body
                response.length = len(body)
                response.headers["Content-Encoding"] = "gzip"
            self.send_response(response.status)
            for key, value in response.headers.items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(response.length))
            if self.close_connection:
                self.send_header("Connection", "close")
            self.end_headers()
            if self.command == "HEAD":
                return
            if response.file is None:
                self.wfile.write(response.body)
                return
            offset, left = response.start, response.length
            while left > 0:
                # opened for each chunk, never while waiting on the player: Windows won't
                # delete a file that is open, and a paused player can stall a send for minutes
                with open(response.file, "rb") as f:
                    f.seek(offset)
                    chunk = f.read(min(left, 64 * 1024))
                if not chunk:
                    self.close_connection = True
                    break
                self.wfile.write(chunk)
                offset += len(chunk)
                left -= len(chunk)
        except OSError:  # the player stops reading audio it no longer needs
            self.close_connection = True

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = _handle


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # on Windows "reuse" would let a second copy take the same port
    allow_reuse_address = sys.platform != "win32"

    def handle_error(self, request, client_address):  # dropped connections are normal
        pass


def make_server(port: int) -> Server:
    return Server(("127.0.0.1", port), Handler)


# ---------------- the phone remote ----------------

REMOTE_FILES = {"fade-mixer.js": "js/fade-mixer.js", "remote.js": "js/remote.js", "remote.css": "css/remote.css", "icon.png": "favicon.png"}


def remote_route(req: Request) -> Response:
    """What a phone may ask for: only under /r/<secret>/, and only playback, library and lyric operations."""
    segments = req.path.lstrip("/").split("/")
    if len(segments) < 2 or segments[0] != "r" or not remote.token_ok(segments[1]):
        return not_found()
    rest = segments[2:]
    p = paths()
    match (req.method, rest):
        case ("GET", [""]):
            return static_response("remote.html", req.headers.get("If-None-Match"))
        case ("GET", [name]) if name in REMOTE_FILES:
            return static_response(REMOTE_FILES[name], req.headers.get("If-None-Match"))
        case ("GET", ["state"]):
            phone = (req.param("c") or "phone")[:40]
            state = remote.phone_state(phone, req.param("out") == "1", _number(req.param("v")))
            return Response(200, json.dumps(state).encode(), {"Content-Type": "application/json", "Cache-Control": "no-store"})
        case ("GET", ["library"]):
            fields = ("id", "title", "artist", "cover", "album")
            tracks = [{k: t.get(k) for k in fields} for t in json.loads(library.library_json())]
            with lock():
                playlists = [{k: pl.get(k) for k in ("id", "name", "track_ids")} for pl in library.load_playlists()]
            return ok({"tracks": tracks, "playlists": playlists})
        case ("GET" | "POST", ["lyrics"]):
            ident = req.text_param("id")
            if not ident or ident != remote.current_track() or not library.safe_track_path(ident):
                return not_found()
            if req.method == "GET":
                return track_lyrics(ident, False)
            if req.param("ai") == "1":
                if not library.lyrics_enabled() or not aisync.enqueue(ident):
                    return err(400, "AI sync unavailable")
                result = ok({"ai": "pending"})
            else:
                result = track_lyrics(ident, True)
            remote.send_command({"cmd": "lyrics-updated", "id": ident})
            return result
        case ("POST", ["cmd"]):
            body = req.obj()
            return ok({"ok": remote.send_command({k: body[k] for k in ("cmd", "to", "id", "playlist") if k in body})})
        case ("GET", ["audio", name]):
            file = library.safe_track_path(name)
            return serve_file(file, req.headers.get("Range"), CACHE_REVALIDATE) if file else not_found()
        case ("GET", ["cover", *name]):
            file = under(p.covers, name)
            return serve_file(file, None, CACHE_FOREVER) if file else not_found()
    return not_found()


class RemoteHandler(Handler):
    uploads = False
    local_only = False
    router = staticmethod(remote_route)


def make_remote_server(host: str, port: int) -> Server:
    return Server((host, port), RemoteHandler)
