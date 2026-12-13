"""Music discovery through Deezer's public API (no key needed). Songs come back in the same
shape as catalog search results, so they can be downloaded through the normal catalog job, and
carry a 30 s `preview` URL for instant listening."""

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from ..base import util

API = "https://api.deezer.com"
TTL = 20 * 60  # preview URLs are signed and expire after about an hour

_cache: dict = {}
_cache_lock = threading.Lock()
_throttle_lock = threading.Lock()
_last_call = 0.0


class CatalogError(Exception):
    pass


def _cached(key: str, fill):
    """Runs `fill` unless a fresh result is cached; only complete results are cached."""
    with _cache_lock:
        hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < TTL:
        return hit[1]
    value, complete = fill()
    if complete:
        with _cache_lock:
            _cache[key] = (time.monotonic(), value)
    return value


def _get(path: str) -> dict:
    """Deezer allows about 50 requests per 5 s, so calls are spaced and a quota error retried."""
    global _last_call
    for attempt in range(3):
        with _throttle_lock:
            wait = 0.12 - (time.monotonic() - _last_call)
            if wait > 0:
                time.sleep(wait)
            _last_call = time.monotonic()
        try:
            value = json.loads(util.http_get_text(f"{API}{path}", 12, 1))
        except util.HttpError:
            raise CatalogError("Couldn't reach the music catalog. Check your connection and try again.") from None
        except ValueError as e:
            raise CatalogError(str(e)) from None
        error = value.get("error")
        if isinstance(error, dict):
            if error.get("code") == 4 and attempt < 2:
                time.sleep(1.2)
                continue
            raise CatalogError(error.get("message") or "Catalog error")
        return value
    raise CatalogError("Catalog is busy, try again")


def _data(value: dict) -> list:
    data = value.get("data")
    return data if isinstance(data, list) else []


def _artist_json(a: dict) -> dict:
    return {"id": a.get("id"), "name": a.get("name"), "picture": a.get("picture_medium"), "fans": a.get("nb_fan")}


def _track_item(t: dict, because: str):
    from . import download

    ident, title = t.get("id"), t.get("title")
    if not isinstance(ident, int) or not isinstance(title, str):
        return None
    artist = (t.get("artist") or {}).get("name") or ""
    key = f"deezer:{ident}"
    album = t.get("album") or {}
    cover_xl = album.get("cover_xl") or album.get("cover_big") or ""
    duration = t.get("duration") or 0
    return {
        "kind": "catalog",
        "id": key,
        "title": title,
        "artist": artist,
        "artist_id": (t.get("artist") or {}).get("id"),
        "album": album.get("title"),
        "duration": duration,
        "thumbnail": album.get("cover_medium") or cover_xl,
        "preview": t.get("preview"),
        "because": because,
        "in_library": download.catalog_in_library(key, artist, title),
        "catalog": {"id": key, "title": title, "artist": artist, "album": album.get("title"), "duration": duration, "cover": cover_xl},
    }


def _items(value: dict, because: str) -> list:
    return [item for item in (_track_item(t, because) for t in _data(value)) if item]


def _resolve_artist(name: str) -> dict:
    found = _data(_get(f"/search/artist?limit=5&q={util.quote_all(name)}"))
    lower = name.lower()
    for a in found:
        if str(a.get("name", "")).lower() == lower:
            return a
    if found:
        return found[0]
    raise CatalogError(f"No artist named {name}")


def similar(name: str, n: int, per: int) -> dict:
    """Artists related to `name`, each with a few top songs."""
    n, per = max(1, min(n, 12)), max(1, min(per, 6))

    def fill():
        artist = _resolve_artist(name)
        related = _data(_get(f"/artist/{artist.get('id')}/related?limit={n}"))
        failed = threading.Event()

        def with_tracks(a):
            if not isinstance(a.get("id"), int):
                return None
            try:
                tracks = _items(_get(f"/artist/{a['id']}/top?limit={per + 3}"), name)
            except CatalogError:
                failed.set()
                tracks = []
            return {**_artist_json(a), "tracks": [t for t in tracks if t["in_library"] is False][:per]}

        with ThreadPoolExecutor(max_workers=max(1, len(related))) as pool:
            out = [j for j in pool.map(with_tracks, related) if j]
        complete = not failed.is_set()
        return {"artist": _artist_json(artist), "related": out, "complete": complete}, complete

    return _cached(f"similar:{name.lower()}:{n}:{per}", fill)


def artist(ident: int) -> dict:
    def fill():
        info = _get(f"/artist/{ident}")
        name = info.get("name") or ""
        top = _get(f"/artist/{ident}/top?limit=20")
        try:
            related = _get(f"/artist/{ident}/related?limit=12")
        except CatalogError:
            related = {}
        return {
            "artist": _artist_json(info),
            "tracks": _items(top, name),
            "related": [_artist_json(a) for a in _data(related)],
        }, True

    return _cached(f"artist:{ident}", fill)


def genres() -> dict:
    def fill():
        found = [g for g in _data(_get("/genre")) if isinstance(g.get("id"), int) and g["id"] != 0]
        return {"genres": [{"id": g["id"], "name": g.get("name"), "picture": g.get("picture_medium")} for g in found]}, True

    return _cached("genres", fill)


def genre(ident: int) -> dict:
    """A genre's chart songs and popular artists."""

    def fill():
        tracks = _get(f"/chart/{ident}/tracks?limit=40")
        try:
            artists = _get(f"/genre/{ident}/artists")
        except CatalogError:
            artists = {}
        return {"tracks": _items(tracks, ""), "artists": [_artist_json(a) for a in _data(artists)[:12]]}, True

    return _cached(f"genre:{ident}", fill)
