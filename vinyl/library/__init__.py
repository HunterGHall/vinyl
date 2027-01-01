"""The library: tracks on disk plus the JSON records that describe them (metadata, play counts,
loudness, download sources, settings, playlists)."""

import json
import math
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..base import db, store, util
from ..base.store import lock, paths, read_arr, read_obj, save

AUDIO_EXTS = ["mp3", "wav", "m4a", "flac", "ogg", "opus", "aac"]
TRANSITION_MODES = ["off", "gapless", "crossfade"]
TARGET_LUFS = -14.0  # what every track is levelled to (streaming-service norm)


def _number(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _text(v) -> str:
    return v if isinstance(v, str) else ""


# ---------------- file helpers ----------------


def mtime(path: Path):
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def find_track_paths() -> list:
    library = paths().library
    library.mkdir(parents=True, exist_ok=True)
    try:
        found = [p for p in library.iterdir() if p.suffix[1:].lower() in AUDIO_EXTS and p.is_file()]
    except OSError:
        found = []
    return sorted(found, key=lambda p: p.name.lower())


def safe_track_path(track_id: str):
    """The library file for a track id, or None if the id isn't a plain filename inside the
    library (ids arrive from the client)."""
    if not track_id or track_id in (".", "..") or "\0" in track_id:
        return None
    path = paths().library / track_id
    try:
        if path.parent.resolve(strict=True) != paths().library.resolve(strict=True):
            return None
    except OSError:
        return None
    return path if path.name == track_id else None


def cover_path_for(audio: Path) -> Path:
    return paths().covers / f"{audio.stem}.jpg"


def cover_url(audio: Path):
    cover = cover_path_for(audio)
    if not cover.is_file():
        return None
    return f"/covers/{util.quote(cover.name)}?v={int(mtime(cover) or 0)}"


# ---------------- durations ----------------


def _ffprobe_duration(path: Path):
    try:
        out = util.run(["ffprobe", "-v", "quiet", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", path])
    except OSError as e:
        store.warn(f"ffprobe couldn't read the length of {path.name}: {e}")
        return None
    try:
        value = float(out.stdout.decode("utf-8", "replace").strip())
    except ValueError:
        value = None
    if value is None or not math.isfinite(value):
        store.warn(f"ffprobe couldn't read the length of {path.name}")
        return None
    return value


# Song lengths live in the `durations` table (track_id -> mtime, seconds) so a launch doesn't
# re-run ffprobe (~0.15 s each) over the whole library.
def _cached_duration(name: str, m: float):
    row = db.connection().execute("SELECT mtime, seconds FROM durations WHERE track_id = ?", (name,)).fetchone()
    return row["seconds"] if row and abs(row["mtime"] - m) < 1e-3 else None


def track_duration(path: Path) -> float:
    """Length in seconds, from the cache when the file is unchanged."""
    m = mtime(path)
    if m is None:
        return 0.0
    cached = _cached_duration(path.name, m)
    if cached is not None:
        return cached
    d = _ffprobe_duration(path)
    if d is None:
        return 0.0  # failures aren't remembered
    conn = db.connection()
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO durations(track_id, mtime, seconds) VALUES (?, ?, ?)",
            (path.name, m, d),
        )
    return d


def warm_durations(tracks: list) -> None:
    """Measures every uncached song up front, several at a time."""
    missing = [p for p in tracks if mtime(p) is not None and _cached_duration(p.name, mtime(p) or 0) is None]
    if len(missing) < 2:
        return
    with ThreadPoolExecutor(max_workers=min(8, len(missing))) as pool:
        list(pool.map(track_duration, missing))


def _spawn(target, *args) -> None:
    threading.Thread(target=target, args=args, daemon=True).start()


def start_background_tasks() -> None:
    # Read every song's length now, while the window is still opening, so the first request for
    # the library doesn't have to wait for ffprobe.
    _spawn(lambda: warm_durations(find_track_paths()))

    def later():
        time.sleep(8)
        backfill_albums_async()

    _spawn(later)


def start_services() -> None:
    """The background work the running app does. Measuring loudness runs ffmpeg over every new
    song, so it waits for the first screen to load."""
    start_background_tasks()

    def later():
        time.sleep(5)
        scan_loudness_async()

    _spawn(later)


# ---------------- metadata (user-edited names) ----------------


def _meta_row_to_entry(row) -> dict:
    out = {}
    if row["title"] is not None:
        out["title"] = row["title"]
    if row["artist"] is not None:
        out["artist"] = row["artist"]
    if row["album"] is not None:
        out["album"] = row["album"]
    if row["auto"]:
        out["auto"] = True
    if row["album_checked"]:
        out["album_checked"] = True
    return out


def load_meta() -> dict:
    """{track_id: {title, artist, album, auto, album_checked}} - only the fields that are set."""
    return {
        row["track_id"]: _meta_row_to_entry(row)
        for row in db.connection().execute(
            "SELECT track_id, title, artist, album, auto, album_checked FROM meta"
        )
    }


def _write_meta_entry(conn, track_id: str, entry: dict) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO meta(track_id, title, artist, album, auto, album_checked)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (
            track_id,
            entry.get("title") if isinstance(entry.get("title"), str) else None,
            entry.get("artist") if isinstance(entry.get("artist"), str) else None,
            entry.get("album") if isinstance(entry.get("album"), str) else None,
            1 if entry.get("auto") is True else 0,
            1 if entry.get("album_checked") is True else 0,
        ),
    )


def save_meta(meta: dict) -> None:
    """Replaces every stored metadata row with the contents of `meta` (dict of track_id -> entry
    dict). An empty dict wipes the table."""
    conn = db.connection()
    with conn:
        conn.execute("DELETE FROM meta")
        for track_id, entry in meta.items():
            if isinstance(entry, dict):
                _write_meta_entry(conn, track_id, entry)
    store.META_VERSION.bump()
    store.DATA_VERSION.bump()


def set_meta_entry(track_id: str, entry: dict | None) -> None:
    """Writes one track's metadata (or clears it when `entry` is None)."""
    conn = db.connection()
    with conn:
        if entry is None:
            conn.execute("DELETE FROM meta WHERE track_id = ?", (track_id,))
        else:
            _write_meta_entry(conn, track_id, entry)
    store.META_VERSION.bump()
    store.DATA_VERSION.bump()


def _meta_entry(meta: dict, name: str) -> dict:
    entry = meta.get(name)
    return entry if isinstance(entry, dict) else {}


def name_fields(path: Path, meta: dict):
    """(title, artist) - by default from an "Artist - Title.ext" filename; a title/artist stored
    in the metadata file takes precedence."""
    name = path.stem.replace("\u29f8", "/")
    artist, sep, title = name.partition(" - ")
    if not sep:
        artist, title = "", name
    override = _meta_entry(meta, path.name)
    if isinstance(override.get("title"), str):
        title = override["title"]
    if isinstance(override.get("artist"), str):
        artist = override["artist"]
    return title, artist


def remember_real_names(final_path: Path, title: str, artist: str) -> None:
    """Filenames can't hold / \\ : * ? " < > | so they're swapped for "_" on disk. When the real
    title/artist differ from what the filename gives back only in punctuation, keep them in the
    metadata table (flagged "auto" so the song doesn't count as user-edited)."""
    title, artist = title.strip(), artist.strip()
    if not title:
        return
    on_disk = name_fields(final_path, {})
    if (title, artist) == on_disk:
        return
    if util.words(title) != util.words(on_disk[0]) or util.words(artist) != util.words(on_disk[1]):
        return
    set_meta_entry(final_path.name, {"title": title, "artist": artist, "auto": True})


# ---------------- stats ----------------


def load_stats() -> dict:
    """{track_id: play_count} across every song that has been played."""
    return {row["track_id"]: row["count"] for row in db.connection().execute("SELECT track_id, count FROM plays")}


def clear_stats() -> None:
    conn = db.connection()
    with conn:
        conn.execute("DELETE FROM plays")
    store.DATA_VERSION.bump()


def set_play_count(track_id: str, count: int) -> None:
    conn = db.connection()
    with conn:
        if count:
            conn.execute("INSERT OR REPLACE INTO plays(track_id, count) VALUES (?, ?)", (track_id, int(count)))
        else:
            conn.execute("DELETE FROM plays WHERE track_id = ?", (track_id,))
    store.DATA_VERSION.bump()


def plays_of(stats: dict, name: str) -> int:
    return int(_number(stats.get(name)) or 0)


def record_play(track_id: str) -> int:
    conn = db.connection()
    with conn:
        conn.execute(
            "INSERT INTO plays(track_id, count) VALUES (?, 1)"
            " ON CONFLICT(track_id) DO UPDATE SET count = count + 1",
            (track_id,),
        )
        row = conn.execute("SELECT count FROM plays WHERE track_id = ?", (track_id,)).fetchone()
    store.DATA_VERSION.bump()
    # Timestamped listening history (newest last, capped) feeds "recently played" and the
    # recommendations. It is only ever appended to: one short line per play.
    _append_history(track_id)
    return int(row["count"])


# ---------------- listening history ----------------
# `history` table: one row per play, in insertion order. Kept trimmed to the most recent
# HISTORY_CAP plays.

HISTORY_CAP = 2000


def _append_history(track_id: str) -> None:
    conn = db.connection()
    with conn:
        conn.execute("INSERT INTO history(track_id, at) VALUES (?, ?)", (track_id, store.now()))
        # Trim lazily, only when the overshoot is big enough that the occasional cleanup is cheap.
        count = conn.execute("SELECT COUNT(*) FROM history").fetchone()[0]
        if count > HISTORY_CAP + HISTORY_CAP // 4:
            conn.execute(
                "DELETE FROM history WHERE id NOT IN (SELECT id FROM history ORDER BY id DESC LIMIT ?)",
                (HISTORY_CAP,),
            )


def _write_history(entries: list) -> None:
    """Replaces the listening history with `entries` (used when scrubbing deleted tracks)."""
    conn = db.connection()
    with conn:
        conn.execute("DELETE FROM history")
        conn.executemany(
            "INSERT INTO history(track_id, at) VALUES (?, ?)",
            [
                (e["id"], float(e["at"]))
                for e in entries
                if isinstance(e, dict) and isinstance(e.get("id"), str) and _number(e.get("at")) is not None
            ],
        )


def load_history() -> list:
    """The most recent plays, oldest first."""
    rows = db.connection().execute(
        "SELECT track_id, at FROM history ORDER BY id DESC LIMIT ?", (HISTORY_CAP,)
    ).fetchall()
    return [{"id": row["track_id"], "at": row["at"]} for row in reversed(rows)]


def clear_history() -> None:
    conn = db.connection()
    with conn:
        conn.execute("DELETE FROM history")


# ---------------- likes ----------------
# `likes` table: track_id (PK) and the time it was liked. Returned to callers as the historical
# [{"id": ..., "at": ...}] shape, oldest first.


def load_likes() -> list:
    return [
        {"id": row["track_id"], "at": row["at"]}
        for row in db.connection().execute("SELECT track_id, at FROM likes ORDER BY at")
    ]


def set_liked(track_id: str, liked: bool) -> bool:
    conn = db.connection()
    with conn:
        if liked:
            conn.execute("INSERT OR IGNORE INTO likes(track_id, at) VALUES (?, ?)", (track_id, store.now()))
        else:
            conn.execute("DELETE FROM likes WHERE track_id = ?", (track_id,))
    return liked


def clear_likes() -> None:
    conn = db.connection()
    with conn:
        conn.execute("DELETE FROM likes")


def forget_likes_for(track_ids) -> None:
    ids = list(track_ids)
    if not ids:
        return
    conn = db.connection()
    with conn:
        conn.executemany("DELETE FROM likes WHERE track_id = ?", [(t,) for t in ids])


# ---------------- loudness ----------------

# _MEASURE_LOCK keeps ffmpeg to one measurement at a time.
_MEASURE_LOCK = threading.Lock()
_scan_running = threading.Lock()
LUFS_RE = re.compile(r"I:\s+(-?\d+(?:\.\d+)?)\s+LUFS")
PEAK_RE = re.compile(r"Peak:\s+(-?\d+(?:\.\d+)?)\s+dBFS")


def load_loudness() -> dict:
    """{track_id: {"mtime": ..., "lufs": ..., "peak": ...}} for every measured track."""
    return {
        row["track_id"]: {"mtime": row["mtime"], "lufs": row["lufs"], "peak": row["peak"]}
        for row in db.connection().execute("SELECT track_id, mtime, lufs, peak FROM loudness")
    }


def clear_loudness() -> None:
    conn = db.connection()
    with conn:
        conn.execute("DELETE FROM loudness")
    store.DATA_VERSION.bump()


def _measure_loudness(path: Path):
    """(integrated LUFS, peak dBFS), or None if it can't be measured."""
    try:
        out = util.run(["ffmpeg", "-nostats", "-hide_banner", "-i", path, "-af", "ebur128=peak=true:framelog=quiet", "-f", "null", "-"])
    except OSError as e:
        store.warn(f"Loudness measurement failed for {path.name}: {e}")
        return None
    summary = out.stderr.decode("utf-8", "replace").split("Summary:")[-1]
    lufs, peak = LUFS_RE.findall(summary), PEAK_RE.findall(summary)
    return (float(lufs[-1]), float(peak[-1])) if lufs and peak else None


def _gain_db_from(lufs: float, peak: float) -> float:
    """Gain to reach the target loudness, capped so boosting never clips and one odd file can't
    swing too far."""
    return round(max(min(TARGET_LUFS - lufs, -peak - 1.0), -15.0), 2)


def cached_gain_db(path: Path, loudness: dict):
    entry = loudness.get(path.name)
    if not isinstance(entry, dict):
        return None
    m, lufs, peak = (_number(entry.get(k)) for k in ("mtime", "lufs", "peak"))
    current = mtime(path)
    if None in (m, lufs, peak, current) or abs(m - current) >= 1e-3:
        return None
    return _gain_db_from(lufs, peak)


def _cached_gain_for(path: Path):
    m = mtime(path)
    if m is None:
        return None
    row = db.connection().execute(
        "SELECT mtime, lufs, peak FROM loudness WHERE track_id = ?", (path.name,)
    ).fetchone()
    if row is None or abs(row["mtime"] - m) >= 1e-3:
        return None
    return _gain_db_from(row["lufs"], row["peak"])


def ensure_loudness(path: Path):
    """Measures (if not cached) and returns the gain in dB, or None."""
    gain = _cached_gain_for(path)
    if gain is not None:
        return gain
    with _MEASURE_LOCK:
        gain = _cached_gain_for(path)
        if gain is not None:
            return gain  # measured by someone else while this waited its turn
        measured = _measure_loudness(path)
        if measured is None:
            return None
        if not path.is_file():
            return None  # deleted while it was being measured: don't write it back
        current = mtime(path)
        if current is None:
            return None
        conn = db.connection()
        with conn:
            conn.execute(
                "INSERT OR REPLACE INTO loudness(track_id, mtime, lufs, peak) VALUES (?, ?, ?, ?)",
                (path.name, current, measured[0], measured[1]),
            )
        store.DATA_VERSION.bump()
        return _gain_db_from(*measured)


def scan_loudness_async() -> None:
    if not _scan_running.acquire(blocking=False):
        return

    def scan():
        try:
            for path in find_track_paths():
                ensure_loudness(path)
        finally:
            _scan_running.release()

    _spawn(scan)


# ---------------- track -> JSON ----------------


def track_to_dict(path: Path, stats: dict, loudness: dict, meta: dict) -> dict:
    title, artist = name_fields(path, meta)
    name = path.name
    entry = meta.get(name)
    return {
        "edited": isinstance(entry, dict) and entry.get("auto") is not True,
        "gain_db": cached_gain_db(path, loudness),
        "id": name,
        "title": title,
        "artist": artist,
        "duration": track_duration(path),
        "cover": cover_url(path),
        "album": _text(_meta_entry(meta, name).get("album")),
        "plays": plays_of(stats, name),
        "added": mtime(path) or 0.0,
    }


# ---------------- download sources (duplicate detection) ----------------
# A stable source key ("yt:<video id>" / "spotify:<track id>") -> the library filename.

SPOTIFY_KEY_RE = re.compile(r"open\.spotify\.com/(?:intl-[a-z]+/)?track/([A-Za-z0-9]+)|spotify:track:([A-Za-z0-9]+)")
YT_KEY_RE = re.compile(r"(?:[?&]v=|youtu\.be/|/shorts/|/embed/)([A-Za-z0-9_-]{11})")


def load_sources() -> dict:
    return {row["source_key"]: row["track_id"] for row in db.connection().execute("SELECT source_key, track_id FROM sources")}


def save_sources(sources: dict) -> None:
    """Replaces every stored source row with `sources`."""
    conn = db.connection()
    with conn:
        conn.execute("DELETE FROM sources")
        conn.executemany(
            "INSERT OR REPLACE INTO sources(source_key, track_id) VALUES (?, ?)",
            [(k, v) for k, v in sources.items() if isinstance(k, str) and isinstance(v, str)],
        )


def clear_sources() -> None:
    conn = db.connection()
    with conn:
        conn.execute("DELETE FROM sources")


def source_key(url: str):
    m = SPOTIFY_KEY_RE.search(url)
    if m:
        return f"spotify:{m.group(1) or m.group(2)}"
    if "youtube.com" in url or "youtu.be" in url:
        m = YT_KEY_RE.search(url)
        if m:
            return f"yt:{m.group(1)}"
    return None


def source_of(track_id: str) -> str:
    """Where a song was downloaded from ("yt:..." or "spotify:..."), or ""."""
    row = db.connection().execute("SELECT source_key FROM sources WHERE track_id = ?", (track_id,)).fetchone()
    return row["source_key"] if row else ""


def existing_for_source(key):
    """Path of the library file already downloaded from this source, if it still exists."""
    if not key:
        return None
    row = db.connection().execute("SELECT track_id FROM sources WHERE source_key = ?", (key,)).fetchone()
    if row is None:
        return None
    path = paths().library / row["track_id"]
    return path if path.is_file() else None


def record_source(key: str, filename: str) -> None:
    conn = db.connection()
    with conn:
        conn.execute("INSERT OR REPLACE INTO sources(source_key, track_id) VALUES (?, ?)", (key, filename))


# ---------------- settings ----------------


def _default_settings() -> dict:
    return {
        "accent_color": "#ffffff",
        "normalize_volume": True,
        "transition_mode": "gapless",  # off | gapless | crossfade
        "crossfade_seconds": 5,
        "lyrics_enabled": True,
        "ai_sync": False,  # the optional AI lyric timing add-on
        "ai_quality": "fast",  # how advanced its models are: fast, better or best
        "discord_presence": False,  # show what is playing on the Discord profile
        "discord_app_id": "",  # the (free) Discord application that names the status
    }


def load_settings() -> dict:
    settings = _default_settings()
    for k, v in read_obj(paths().settings).items():
        if k in settings:
            settings[k] = v
    return settings


def save_settings(settings: dict) -> None:
    save(paths().settings, settings)


def lyrics_enabled() -> bool:
    return load_settings()["lyrics_enabled"] is not False


# ---------------- playlists ----------------


def load_playlists() -> list:
    return [p for p in read_arr(paths().playlists) if isinstance(p, dict)]


def save_playlists(playlists: list) -> None:
    save(paths().playlists, playlists)


def find_playlist(playlists: list, pid: str):
    return next((p for p in playlists if p.get("id") == pid), None)


def track_ids_of(playlist: dict) -> list:
    ids = playlist.get("track_ids")
    return [t for t in ids if isinstance(t, str)] if isinstance(ids, list) else []


def new_id() -> str:
    return uuid.uuid4().hex


def create_playlist_record(name: str) -> dict:
    with lock():
        playlists = load_playlists()
        playlist = {"id": new_id(), "name": name, "track_ids": [], "created": store.now()}
        playlists.append(playlist)
        save_playlists(playlists)
    return dict(playlist)


def rename_playlist_record(pid: str, name: str) -> None:
    with lock():
        playlists = load_playlists()
        playlist = find_playlist(playlists, pid)
        if playlist:
            playlist["name"] = name
            save_playlists(playlists)


def add_track_to_playlist_record(pid: str, track_id: str) -> None:
    with lock():
        playlists = load_playlists()
        playlist = find_playlist(playlists, pid)
        if playlist and track_id not in track_ids_of(playlist):
            playlist["track_ids"] = track_ids_of(playlist) + [track_id]
            save_playlists(playlists)


# ---------------- deleting ----------------


def _remove_if_file(path: Path) -> bool:
    for attempt in range(20):  # Windows refuses while something is reading it: wait that out
        try:
            if not path.is_file():
                return False
            path.unlink()
            return True
        except PermissionError:
            time.sleep(0.1)
        except OSError:
            break
    return False


def delete_tracks(track_ids: list) -> int:
    """Deletes song files (and covers) and scrubs them from playlists, play counts and saved
    edits. Returns how many files were removed."""
    from ..music import lyrics

    deleted, gone = 0, set()
    for track_id in track_ids:
        path = safe_track_path(track_id)
        if path is None:
            continue
        deleted += _remove_if_file(path)
        if path.is_file():  # still there, so keep its cover, likes and playlist places too
            store.warn(f"Couldn't delete {track_id}: the file is in use")
            continue
        gone.add(track_id)
        _remove_if_file(cover_path_for(path))
    if not gone:
        return 0
    invalidate_library_cache()
    with lock():
        playlists = load_playlists()
        for playlist in playlists:
            playlist["track_ids"] = [t for t in track_ids_of(playlist) if t not in gone]
        save_playlists(playlists)
        history = load_history()
        kept_history = [e for e in history if not (isinstance(e, dict) and e.get("id") in gone)]
        if len(kept_history) != len(history):
            _write_history(kept_history)
    forget_likes_for(gone)
    conn = db.connection()
    with conn:
        placeholders = ",".join("?" * len(gone))
        values = tuple(gone)
        conn.execute(f"DELETE FROM plays     WHERE track_id IN ({placeholders})", values)
        conn.execute(f"DELETE FROM durations WHERE track_id IN ({placeholders})", values)
        conn.execute(f"DELETE FROM loudness  WHERE track_id IN ({placeholders})", values)
        conn.execute(f"DELETE FROM meta      WHERE track_id IN ({placeholders})", values)
    store.DATA_VERSION.bump()
    store.META_VERSION.bump()
    for track_id in gone:
        _remove_if_file(lyrics.cache_path(track_id))
    return deleted


# ---------------- albums ----------------
# Album names live in the metadata file next to title/artist. Catalog downloads know theirs;
# everything else is looked up once on the iTunes catalog in the background ("album_checked"
# stops a song with no match being looked up again).


def _current_meta_entry(track_id: str) -> dict:
    row = db.connection().execute(
        "SELECT track_id, title, artist, album, auto, album_checked FROM meta WHERE track_id = ?",
        (track_id,),
    ).fetchone()
    return _meta_row_to_entry(row) if row else {"auto": True}


def remember_album(path: Path, album: str) -> None:
    album = (album or "").strip()
    if not album:
        return
    with lock():
        entry = _current_meta_entry(path.name)
        entry["album"] = album
        entry["album_checked"] = True
        set_meta_entry(path.name, entry)


def _mark_album_checked(name: str) -> None:
    with lock():
        entry = _current_meta_entry(name)
        entry["album_checked"] = True
        set_meta_entry(name, entry)


def clean_album(name: str) -> str:
    """"Boston - Single" / "Boston - EP" -> "Boston"."""
    n = name.strip()
    for suffix in (" - Single", " - EP"):
        if n.endswith(suffix):
            return n[: -len(suffix)].strip()
    return n


def _lookup_album(title: str, artist: str, duration: float):
    from ..music import lyrics

    term = util.quote_all(f"{artist} {title}".strip())
    try:
        url = f"https://itunes.apple.com/search?media=music&entity=song&limit=8&term={term}"
        results = json.loads(util.http_get_text(url, 12, 2))["results"]
    except (util.HttpError, ValueError, KeyError, TypeError):
        return None
    want_title = util.words(lyrics.clean_title(title))
    want_artist = util.words(lyrics.first_artist(artist))
    best = None
    for r in results:
        t, a, album = r.get("trackName"), r.get("artistName"), r.get("collectionName")
        if not (t and a and album) or util.words(lyrics.clean_title(t)) != want_title:
            continue
        ra = util.words(a)
        if want_artist and want_artist not in ra and ra not in want_artist:
            continue
        diff = abs((r.get("trackTimeMillis") or 0) / 1000 - duration) if duration > 0 else 0.0
        if diff <= 15 and (best is None or diff < best[0]):
            best = (diff, clean_album(album))
    return best[1] if best and best[1] else None


_albums_running = threading.Lock()


def backfill_albums_async() -> None:
    """Looks up the album of every song that doesn't have one yet, politely, one at a time."""
    if not _albums_running.acquire(blocking=False):
        return

    def fill():
        try:
            while True:  # songs added while this runs are picked up by going round again
                meta = load_meta()
                todo = [
                    (p, *name_fields(p, meta))
                    for p in find_track_paths()
                    if not _meta_entry(meta, p.name).get("album_checked") and not _meta_entry(meta, p.name).get("album")
                ]
                if not todo:
                    return
                for path, title, artist in todo:
                    if not path.is_file():
                        _mark_album_checked(path.name)
                        continue
                    album = _lookup_album(title, artist, track_duration(path))
                    if album:
                        remember_album(path, album)
                    else:
                        _mark_album_checked(path.name)
                    time.sleep(0.45)
        finally:
            _albums_running.release()

    _spawn(fill)


# ---------------- cached library list ----------------
# The finished JSON is kept in memory and rebuilt only when a song or cover file was added or
# removed (the folders' modified times changed) or a file that feeds the list was written
# (DATA_VERSION). A minute is the longest it is ever reused.

_cache = {"key": None, "at": 0.0, "body": b""}
_cache_lock = threading.Lock()


def invalidate_library_cache() -> None:
    """Call after adding or deleting files: Windows doesn't always update the folder's modified
    time straight away, so the key alone can miss it."""
    with _cache_lock:
        _cache["key"] = None


def _dir_stamp(path: Path) -> int:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0


def library_sig() -> str:
    """Changes when songs are added, removed or renamed, or playlists change (other programs can
    edit them through the API), but not when only play counts change."""
    return f"{_dir_stamp(paths().library)}-{_dir_stamp(paths().covers)}-{_dir_stamp(paths().playlists)}-{store.META_VERSION.value}"


def library_json() -> bytes:
    key = (_dir_stamp(paths().library), _dir_stamp(paths().covers), store.DATA_VERSION.value)
    with _cache_lock:
        if _cache["key"] == key and time.monotonic() - _cache["at"] < 60:
            return _cache["body"]
    stats, loudness, meta = load_stats(), load_loudness(), load_meta()
    tracks = find_track_paths()
    warm_durations(tracks)
    body = store.dumps([track_to_dict(t, stats, loudness, meta) for t in tracks], pretty=False).encode("utf-8")
    with _cache_lock:
        _cache.update(key=key, at=time.monotonic(), body=body)
    return body
