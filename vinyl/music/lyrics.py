"""Lyrics, looked up on LRCLIB by artist/title/length and cached under data/lyrics, so each
song is fetched at most once (a miss is retried after a week, or when the song's name changes)."""

import hashlib
import json
import re
import threading
import time
from pathlib import Path

from .. import library
from ..base import store, util
from ..base.store import lock, paths

LRCLIB_URL = "https://lrclib.net/api/search"
MISS_RETRY_SECONDS = 7 * 24 * 3600

# How far a database entry's length may differ from the file before its timing stops being
# trusted (timed lyrics from another edit drift out of sync):
EXACT_SECONDS = 2.0  # trusted as is
APPROX_SECONDS = 6.0  # timed, but flagged - the user can nudge the timing
TEXT_ONLY_SECONDS = 12.0  # same song, other edit: keep the words, drop the timing

BRACKETS_RE = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]")
SUFFIX_RE = re.compile(r"(?i)\s+-\s+(?:remaster|radio edit|single|from\b|live\b|mono\b|stereo\b|version\b).*$")
SPACES_RE = re.compile(r"\s+")
FIRST_ARTIST_RE = re.compile(r"(?i)\s*(?:,|&|\bfeat\.?|\bft\.?|\bwith\b)\s*")
STAMP_RE = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]")
LEADING_TAGS_RE = re.compile(r"^(?:\[[^\]]*\])+")


def cache_path(track_id: str) -> Path:
    return paths().lyrics / f"{hashlib.sha1(track_id.encode('utf-8')).hexdigest()}.json"


def clean_title(title: str) -> str:
    """Drops "(feat. X)", "[Official Video]", "- Remastered 2011" and similar."""
    t = SUFFIX_RE.sub("", BRACKETS_RE.sub("", title), count=1)
    t = SPACES_RE.sub(" ", t).strip().strip(" -")
    return t or title


def first_artist(artist: str) -> str:
    return FIRST_ARTIST_RE.split(artist, maxsplit=1)[0].strip()


def parse_lrc(text: str) -> list:
    """`[mm:ss.xx]` timed lines -> [{"t": seconds, "text": line}], sorted."""
    lines = []
    for raw in text.splitlines():
        stamps = STAMP_RE.findall(raw)
        if not stamps:
            continue
        content = LEADING_TAGS_RE.sub("", raw).strip()
        for minutes, seconds in stamps:
            lines.append((round(float(minutes) * 60 + float(seconds), 2), content))
    lines.sort(key=lambda line: line[0])
    return [{"t": t, "text": text} for t, text in lines]


def _search(params: dict) -> list:
    query = "&".join(f"{k}={util.quote_all(v)}" for k, v in params.items())
    with util.http_open(f"{LRCLIB_URL}?{query}", 10, {"User-Agent": "music-player-local/1.0 (personal project)"}) as resp:
        value = json.loads(resp.read())
    return value if isinstance(value, list) else []


def _duration(r: dict) -> float:
    d = r.get("duration")
    return float(d) if isinstance(d, (int, float)) else 0.0


TIER_RANK = {"exact": 0, "approximate": 1, "text": 2}


def pick(results: list, titles: list, artists: list, duration: float):
    """The best database entry for the song as (entry, diff, tier): same title and artist and a
    similar length (to avoid live/remix versions), preferring timed lyrics."""
    title_words = [util.words(t) for t in titles]
    artist_words = [util.words(a) for a in artists if a]

    def usable(r):
        if not (r.get("syncedLyrics") or r.get("plainLyrics") or r.get("instrumental") is True):
            return False
        if util.words(r.get("trackName") or "") not in title_words:
            return False
        if not artist_words:
            return True
        ra = util.words(r.get("artistName") or "")
        return any(w and (w in ra or ra in w) for w in artist_words)

    candidates = [r for r in results if isinstance(r, dict) and usable(r)]
    if duration <= 0:
        if not candidates:
            return None
        return min(candidates, key=lambda r: not r.get("syncedLyrics")), None, "exact"
    for tolerance, tier in ((EXACT_SECONDS, "exact"), (APPROX_SECONDS, "approximate"), (TEXT_ONLY_SECONDS, "text")):
        close = [r for r in candidates if abs(_duration(r) - duration) <= tolerance]
        if close:
            best = min(close, key=lambda r: (not r.get("syncedLyrics"), abs(_duration(r) - duration)))
            return best, round(duration - _duration(best), 1), tier
    return None


def _fetch(title: str, artist: str, duration: float) -> dict:
    """Looks the song up, retrying with a cleaned-up title and the first credited artist.
    Raises only on network failures."""
    clean, first = clean_title(title), first_artist(artist)
    attempts = list(dict.fromkeys([(title, artist), (clean, artist), (clean, first)]))
    searches = [{"track_name": t, **({"artist_name": a} if a else {})} for t, a in attempts]
    searches.append({"q": f"{first} {clean}".strip()})

    def rank(found):
        return (TIER_RANK[found[2]], abs(found[1] or 0.0))

    best = None
    for params in searches:
        candidate = pick(_search(params), [title, clean], [artist, first], duration)
        if candidate and (best is None or rank(candidate) < rank(best)):
            best = candidate
        if best and best[2] == "exact":
            break
    if best is None:
        return {"status": "none"}
    entry, diff, tier = best
    synced, plain = entry.get("syncedLyrics"), entry.get("plainLyrics")
    if entry.get("instrumental") is True and not plain and not synced:
        return {"status": "instrumental"}
    timed = parse_lrc(synced) if synced else None
    if not plain and timed:
        plain = "\n".join(line["text"] for line in timed)
    return {
        "status": "found",
        # a different edit of the song has different timing, so only the words are kept
        "synced": timed if tier != "text" else None,
        "plain": plain or None,
        "timing": tier,
        "duration_diff": diff,  # file length minus the database entry's length, in seconds
        "match": {"title": entry.get("trackName"), "artist": entry.get("artistName"), "duration": entry.get("duration")},
    }


def lyrics_for(path: Path, refresh: bool) -> dict:
    """The lyrics result for a song: from the cache when it's still good, otherwise looked up
    (and cached). Network errors are raised, never cached."""
    title, artist = library.name_fields(path, library.load_meta())
    query = {"title": title, "artist": artist}
    cache_file = cache_path(path.name)

    if cache_file.is_file() and not refresh:
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            result = cached.get("result")
        except (OSError, ValueError, AttributeError) as e:
            store.warn(f"Unreadable lyrics cache for {path.name} ({e}); looking it up again")
            result = None
        if isinstance(result, dict):
            status = result.get("status")
            expired = status == "none" and store.now() - (cached.get("fetched") or 0) > MISS_RETRY_SECONDS
            # entries saved before lengths were checked strictly: look them up again if the
            # cached version's length is clearly not this file's
            matched = (result.get("match") or {}).get("duration")
            unchecked = (
                status == "found" and "timing" not in result and bool(matched)
                and abs(library.track_duration(path) - matched) > EXACT_SECONDS
            )
            if cached.get("query") == query and not expired and not unchecked:
                return {**result, "offset": cached.get("offset", 0)}

    result = _fetch(title, artist, library.track_duration(path))
    with lock():
        # a fresh lookup may be a different edit, so any saved timing nudge starts over
        entry = {"query": query, "fetched": store.now(), "offset": 0, "result": result}
        try:
            store.write_json(cache_file, entry, pretty=True, backup=False)
        except OSError as e:
            store.warn(f"Couldn't cache lyrics: {e}")
    return {**result, "offset": 0}


def save_offset(track_id: str, offset: float) -> None:
    """Saves a per-song timing nudge. Raises LookupError when there are no saved lyrics."""
    cache_file = cache_path(track_id)
    with lock():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            cached["offset"] = offset
        except (OSError, ValueError, TypeError):
            raise LookupError("No lyrics saved for this song") from None
        store.write_json(cache_file, cached, pretty=True, backup=False)


def _queue_ai(track_id: str) -> None:
    from . import aisync  # aisync builds on this module

    aisync.enqueue(track_id)


def fetch_with_song(path: Path) -> None:
    """Fetches a freshly downloaded song's lyrics as part of its download. Never fails."""
    if not library.lyrics_enabled():
        return
    try:
        lyrics_for(path, False)
        _queue_ai(path.name)
    except Exception as e:  # offline or the service is down: they load on demand later
        store.info(f"Lyrics lookup failed for {path.name}: {e}")


def prefetch_async(track_ids: list) -> None:
    """After an import, looks the new songs' lyrics up in the background."""
    ids = [t for t in dict.fromkeys(track_ids) if t]
    if not ids or not library.lyrics_enabled():
        return

    def work():
        for track_id in ids:
            path = library.safe_track_path(track_id)
            if path is None or not path.is_file():
                continue
            try:
                lyrics_for(path, False)
                _queue_ai(track_id)
            except Exception:
                return  # offline - stop quietly
            time.sleep(0.4)  # be gentle with the free service

    threading.Thread(target=work, daemon=True).start()
