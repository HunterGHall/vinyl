"""Music discovery through Deezer's public API (no key needed). Songs come back in the same
shape as catalog search results, so they can be downloaded through the normal catalog job, and
carry a 30 s `preview` URL for instant listening."""

import json
import re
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


def _plain_name(s) -> str:
    return re.sub(r"[^a-z0-9]", "", re.sub(r"[\(\[][^\)\]]*[\)\]]", "", str(s or "").lower()))


def album(artist_name: str, name: str) -> dict:
    """Every song on an album, as catalog items (nothing is downloaded). `found` is false when Deezer has no match."""

    def fill():
        q = util.quote_all(f'artist:"{artist_name}" album:"{name}"')
        found = _data(_get(f"/search/album?limit=8&q={q}"))
        want, who = _plain_name(name), _plain_name(artist_name)
        best = None
        for a in found:  # same album name by the same artist; a deluxe edition still counts
            title, by = _plain_name(a.get("title")), _plain_name((a.get("artist") or {}).get("name"))
            if title and (title == want or title.startswith(want) or want.startswith(title)) and (by == who or who in by or by in who):
                if best is None or title == want:
                    best = a
                if title == want:
                    break
        if not best or not isinstance(best.get("id"), int):
            return {"found": False, "tracks": []}, True
        tracks = _data(_get(f"/album/{best['id']}/tracks?limit=100"))
        cover = {k: best.get(k) for k in ("title", "cover_medium", "cover_big", "cover_xl")}
        items = _items({"data": [{**t, "album": cover, "artist": t.get("artist") or best.get("artist")} for t in tracks]}, "")
        return {"found": True, "album": {"id": best["id"], "title": best.get("title"), "cover": best.get("cover_xl") or best.get("cover_big")}, "tracks": items}, True

    return _cached(f"album:{_plain_name(artist_name)}:{_plain_name(name)}", fill)


WIKI = "https://en.wikipedia.org/api/rest_v1/page/summary/"
MUSIC_WORDS = re.compile(r"\b(singer|songwriter|rapper|musician|band|duo|trio|group|producer|dj|composer|vocalist|instrumentalist|rock|pop|hip hop)\b", re.I)
PAGE_NAMES = ("", " (band)", " (musician)", " (singer)", " (rapper)", " (group)", " (duo)", " (singer-songwriter)")
BIO_CHARS = 700
MIN_FANS = 1000


def _plain(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _short(text: str) -> str:
    """The opening of a Wikipedia summary, cut at a sentence end."""
    if len(text) <= BIO_CHARS:
        return text
    cut = text[:BIO_CHARS]
    end = max(cut.rfind(". "), cut.rfind("! "))
    return cut[: end + 1] if end > 200 else cut.rstrip() + "…"


def _wiki_page(title: str, name: str):
    """(summary or None, reached): one candidate page."""
    try:
        page = json.loads(util.http_get_text(WIKI + util.quote_all(title.replace(" ", "_")), 10, 1))
    except util.HttpError as e:
        return None, e.code == 404
    except ValueError:
        return None, True
    if page.get("type") != "standard" or _plain(re.sub(r"\s*\(.*\)$", "", page.get("title", ""))) != _plain(name):
        return None, True
    if not MUSIC_WORDS.search(f"{page.get('description') or ''} {(page.get('extract') or '')[:240]}"):
        return None, True
    extract = (page.get("extract") or "").strip()
    if not extract:
        return None, True
    url = ((page.get("content_urls") or {}).get("desktop") or {}).get("page")
    return {"text": _short(extract), "url": url, "image": (page.get("thumbnail") or {}).get("source")}, True


def _wiki(name: str):
    """The artist's English Wikipedia summary, or None. Only a page that is about a musician or band and has the
    artist's name is taken, so "Adele" is not mixed up with a place or a person with the same name.
    Returns (summary, complete): complete is False when Wikipedia could not be reached."""
    with ThreadPoolExecutor(max_workers=len(PAGE_NAMES)) as pool:
        results = list(pool.map(lambda suffix: _wiki_page(name + suffix, name), PAGE_NAMES))
    for summary, _ in results:  # the plain name first, then the more specific ones
        if summary:
            return summary, True
    return None, all(reached for _, reached in results)


def profile(name: str) -> dict:
    """A photo, fan count and short biography for an artist. Deezer gives the photo, Wikipedia the biography;
    either can be missing, and what is found is still returned."""
    name = name.strip()

    def fill():
        out = {"name": name, "id": None, "picture": None, "fans": None, "albums": None, "bio": None, "bio_url": None, "image": None}

        def deezer():
            try:
                found = next((a for a in _data(_get(f"/search/artist?limit=5&q={util.quote_all(name)}")) if _plain(a.get("name")) == _plain(name)), None)
            except CatalogError:
                return None, False
            return found, True

        # the photo and the biography come from different sites: ask both at the same time
        with ThreadPoolExecutor(max_workers=2) as pool:
            photo, bio = pool.submit(deezer), pool.submit(_wiki, name)
            found, photo_complete = photo.result()
            wiki, wiki_complete = bio.result()
        if found and (found.get("nb_fan") or 0) >= MIN_FANS:  # a tiny namesake is more likely a different artist
            out.update(id=found.get("id"), picture=found.get("picture_xl") or found.get("picture_big"), fans=found.get("nb_fan"), albums=found.get("nb_album"))
        if wiki:
            out.update(bio=wiki["text"], bio_url=wiki["url"], image=wiki["image"])
        complete = photo_complete and wiki_complete
        out["complete"] = complete
        return out, complete

    return _cached(f"profile:{name.lower()}", fill)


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
