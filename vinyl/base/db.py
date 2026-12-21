"""SQLite store for the per-track records (plays, durations, loudness, metadata, sources, likes
and listening history). The small files that aren't per-track (settings, playlists, player state)
stay as JSON.

Opened lazily in WAL mode so a read doesn't block while a write is in flight. One connection is
shared across threads: SQLite serialises its own writes, and the connection is opened with
``check_same_thread=False``. The first time this module opens a database, it imports whatever is
in the data folder's JSON files and sets them aside as ``*.migrated`` so later launches start
clean.
"""

import json
import sqlite3
import threading
from pathlib import Path

from . import store

SCHEMA = """
CREATE TABLE IF NOT EXISTS plays (
    track_id TEXT PRIMARY KEY,
    count    INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS durations (
    track_id TEXT PRIMARY KEY,
    mtime    REAL NOT NULL,
    seconds  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS loudness (
    track_id TEXT PRIMARY KEY,
    mtime    REAL NOT NULL,
    lufs     REAL NOT NULL,
    peak     REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS crossfade (
    track_id TEXT NOT NULL,
    level    TEXT NOT NULL,
    side     TEXT NOT NULL,
    mtime    INTEGER NOT NULL,
    size     INTEGER NOT NULL,
    version  INTEGER NOT NULL,
    strength REAL NOT NULL,
    beat     REAL NOT NULL,
    PRIMARY KEY (track_id, level, side)
);

CREATE TABLE IF NOT EXISTS meta (
    track_id      TEXT PRIMARY KEY,
    title         TEXT,
    artist        TEXT,
    album         TEXT,
    auto          INTEGER NOT NULL DEFAULT 0,
    album_checked INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS sources (
    source_key TEXT PRIMARY KEY,
    track_id   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS likes (
    track_id TEXT PRIMARY KEY,
    at       REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS history (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id TEXT NOT NULL,
    at       REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS history_by_time ON history(at);

CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER NOT NULL
);
"""

PRAGMAS = (
    "PRAGMA journal_mode = WAL",
    "PRAGMA synchronous = NORMAL",
    "PRAGMA foreign_keys = ON",
    "PRAGMA busy_timeout = 5000",
)

CURRENT_VERSION = 1

_conn: sqlite3.Connection | None = None
_open_lock = threading.Lock()


def db_path() -> Path:
    return store.paths().data / "vinyl.db"


def _open() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    for pragma in PRAGMAS:
        conn.execute(pragma)
    conn.executescript(SCHEMA)
    return conn


def connection() -> sqlite3.Connection:
    """The shared SQLite connection, opened and migrated on first use."""
    global _conn
    if _conn is None:
        with _open_lock:
            if _conn is None:
                conn = _open()
                _run_migrations(conn)
                _conn = conn
    return _conn


def reset() -> None:
    """Forgets the open connection (tests that point MUSIC_HOME elsewhere call this)."""
    global _conn
    with _open_lock:
        if _conn is not None:
            try:
                _conn.close()
            except sqlite3.Error:
                pass
            _conn = None


# ---------------- migrations ----------------


def _schema_version(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
    return int(row[0] or 0)


def _run_migrations(conn: sqlite3.Connection) -> None:
    if _schema_version(conn) >= CURRENT_VERSION:
        return
    with conn:
        _import_from_json(conn)
        conn.execute("INSERT INTO schema_version(version) VALUES (?)", (CURRENT_VERSION,))


def _read_json(path: Path, default):
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        store.warn(f"Couldn't migrate {path.name} ({e})")
        return default


def _number(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _text(v) -> str:
    return v if isinstance(v, str) else ""


def _import_from_json(conn: sqlite3.Connection) -> None:
    """Lift the existing JSON files into the database, then rename each one aside."""
    data = store.paths().data
    moved: list[Path] = []

    stats = _read_json(data / "stats.json", {})
    if isinstance(stats, dict):
        rows = [(k, int(v)) for k, v in stats.items() if isinstance(k, str) and _number(v) is not None]
        if rows:
            conn.executemany("INSERT OR REPLACE INTO plays(track_id, count) VALUES (?, ?)", rows)
        moved.append(data / "stats.json")

    durations = _read_json(data / "durations.json", {})
    if isinstance(durations, dict):
        rows = []
        for k, v in durations.items():
            if isinstance(k, str) and isinstance(v, list) and len(v) >= 2 and _number(v[0]) is not None and _number(v[1]) is not None:
                rows.append((k, float(v[0]), float(v[1])))
        if rows:
            conn.executemany("INSERT OR REPLACE INTO durations(track_id, mtime, seconds) VALUES (?, ?, ?)", rows)
        moved.append(data / "durations.json")

    loudness = _read_json(data / "loudness.json", {})
    if isinstance(loudness, dict):
        rows = []
        for k, v in loudness.items():
            if not (isinstance(k, str) and isinstance(v, dict)):
                continue
            m, lufs, peak = _number(v.get("mtime")), _number(v.get("lufs")), _number(v.get("peak"))
            if None in (m, lufs, peak):
                continue
            rows.append((k, float(m), float(lufs), float(peak)))
        if rows:
            conn.executemany("INSERT OR REPLACE INTO loudness(track_id, mtime, lufs, peak) VALUES (?, ?, ?, ?)", rows)
        moved.append(data / "loudness.json")

    meta = _read_json(data / "metadata.json", {})
    if isinstance(meta, dict):
        rows = []
        for k, v in meta.items():
            if not (isinstance(k, str) and isinstance(v, dict)):
                continue
            rows.append((
                k,
                _text(v.get("title")) or None,
                _text(v.get("artist")) or None,
                _text(v.get("album")) or None,
                1 if v.get("auto") is True else 0,
                1 if v.get("album_checked") is True else 0,
            ))
        if rows:
            conn.executemany(
                "INSERT OR REPLACE INTO meta(track_id, title, artist, album, auto, album_checked) VALUES (?, ?, ?, ?, ?, ?)",
                rows,
            )
        moved.append(data / "metadata.json")

    sources = _read_json(data / "sources.json", {})
    if isinstance(sources, dict):
        rows = [(k, v) for k, v in sources.items() if isinstance(k, str) and isinstance(v, str)]
        if rows:
            conn.executemany("INSERT OR REPLACE INTO sources(source_key, track_id) VALUES (?, ?)", rows)
        moved.append(data / "sources.json")

    likes = _read_json(data / "likes.json", [])
    if isinstance(likes, list):
        rows = []
        for e in likes:
            if isinstance(e, dict) and isinstance(e.get("id"), str) and _number(e.get("at")) is not None:
                rows.append((e["id"], float(e["at"])))
        if rows:
            conn.executemany("INSERT OR REPLACE INTO likes(track_id, at) VALUES (?, ?)", rows)
        moved.append(data / "likes.json")

    history_path = data / "history.jsonl"
    legacy_history = data / "history.json"
    history_rows = []
    if history_path.is_file():
        try:
            text = history_path.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            store.warn(f"Couldn't migrate history.jsonl ({e})")
            text = ""
        for line in text.split("\n"):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if isinstance(e, dict) and isinstance(e.get("id"), str) and _number(e.get("at")) is not None:
                history_rows.append((e["id"], float(e["at"])))
        moved.append(history_path)
    elif legacy_history.is_file():
        for e in _read_json(legacy_history, []) or []:
            if isinstance(e, dict) and isinstance(e.get("id"), str) and _number(e.get("at")) is not None:
                history_rows.append((e["id"], float(e["at"])))
        moved.append(legacy_history)
    if history_rows:
        conn.executemany("INSERT INTO history(track_id, at) VALUES (?, ?)", history_rows)

    for src in moved:
        try:
            store.replace(src, src.with_name(src.name + ".migrated"))
        except OSError as e:
            store.warn(f"Couldn't archive {src.name}: {e}")
            continue
        src.with_name(src.name + ".bak").unlink(missing_ok=True)
