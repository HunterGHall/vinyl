"""Paths, logging and safe JSON storage.

Everything the app keeps lives in small JSON files. Writes go to a temp file that is then
swapped into place, so a crash or power cut can never leave a half-written file; the previous
good copy is kept as `<name>.bak`, and a file that turns out to be unreadable is set aside and
the backup used instead.
"""

import json
import os
import sys
import threading
import time
import uuid
from functools import cached_property
from pathlib import Path


class Paths:
    def __init__(self, base: Path):
        self.base = base
        self.library = base / "library"
        self.data = base / "data"
        self.covers = self.library / "covers"
        self.static_dir = base / "static"
        self.playlists = self.data / "playlists.json"
        self.stats = self.data / "stats.json"
        self.likes = self.data / "likes.json"
        self.history = self.data / "history.jsonl"  # one JSON object per line, appended to on every play
        self.settings = self.data / "settings.json"
        self.sources = self.data / "sources.json"
        self.loudness = self.data / "loudness.json"
        self.meta = self.data / "metadata.json"
        self.durations = self.data / "durations.json"
        self.player_state = self.data / "player_state.json"
        self.playlist_covers = self.data / "playlist_covers"
        self.lyrics = self.data / "lyrics"


def _default_home() -> Path:
    """The current directory if it already holds a library (running from a checkout), otherwise
    %LOCALAPPDATA%\\Vinyl so an installed copy keeps its music outside the program folder."""
    cwd = Path.cwd()
    if (cwd / "library").is_dir() or (cwd / "data").is_dir():
        return cwd
    root = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME")
    return Path(root) / "Vinyl" if root else cwd


_paths = None
_paths_lock = threading.Lock()


def paths() -> Paths:
    """The directory layout under MUSIC_HOME (or the default home), created on first use."""
    global _paths
    if _paths is None:
        with _paths_lock:
            if _paths is None:
                base = Path(os.environ.get("MUSIC_HOME") or _default_home())
                base.mkdir(parents=True, exist_ok=True)
                p = Paths(base.resolve())
                p.library.mkdir(exist_ok=True)
                p.data.mkdir(exist_ok=True)
                _paths = p
    return _paths


def reset_paths() -> None:
    """Forgets the chosen home (tests point MUSIC_HOME somewhere else and call this)."""
    global _paths
    _paths = None


# The global lock guarding read-modify-write cycles on the JSON files.
_LOCK = threading.RLock()


def lock():
    return _LOCK


def now() -> float:
    return time.time()


# ---------------- logging ----------------

_log_lock = threading.Lock()


def _log_line(level: str, msg: str) -> None:
    line = f"{now():.0f} {level} {msg}\n"
    try:
        p = paths()
        p.data.mkdir(parents=True, exist_ok=True)
        file = p.data / "app.log"
        with _log_lock:
            if file.exists() and file.stat().st_size > 500_000:  # keep the log small
                os.replace(file, p.data / "app.log.1")
            with open(file, "a", encoding="utf-8") as f:
                f.write(line)
    except OSError:
        if sys.stderr:
            sys.stderr.write(line)


def info(msg):
    _log_line("INFO", str(msg))


def warn(msg):
    _log_line("WARNING", str(msg))


def error(msg):
    _log_line("ERROR", str(msg))


# ---------------- JSON files ----------------


class Version:
    """A counter other threads can read; bumped when a file that feeds the song list is written."""

    def __init__(self):
        self.value = 0
        self._lock = threading.Lock()

    def bump(self):
        with self._lock:
            self.value += 1


DATA_VERSION = Version()  # play counts, names/albums, loudness
META_VERSION = Version()  # names/albums only, so the page notices edits without re-reading everything


def replace(src: Path, dst: Path) -> None:
    """os.replace that waits out Windows refusing while another thread is reading the target."""
    for attempt in range(20):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.02)


def dumps(data, pretty: bool) -> str:
    if pretty:
        return json.dumps(data, indent=2, ensure_ascii=False)
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False)


def write_json(path: Path, data, pretty: bool = True, backup: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    name = path.name
    tmp = path.with_name(f"{name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_bytes(dumps(data, pretty).encode("utf-8"))
        if backup and path.is_file():
            try:
                path.with_name(f"{name}.bak").write_bytes(path.read_bytes())
            except OSError as e:
                warn(f"Couldn't back up {name}: {e}")
        replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    if name == "metadata.json":
        META_VERSION.bump()
    if name in ("stats.json", "metadata.json", "loudness.json"):
        DATA_VERSION.bump()


def reformat_json_dir(directory: Path) -> int:
    """Rewrites every JSON file under `directory` with indentation, leaving files that don't
    parse untouched. Returns how many files were rewritten."""
    count = 0
    try:
        entries = list(directory.iterdir())
    except OSError:
        return 0
    for path in entries:
        if path.is_dir():
            count += reformat_json_dir(path)
        elif path.suffix == ".json":
            try:
                value = json.loads(path.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                warn(f"Skipped {path} (not valid JSON)")
                continue
            try:
                write_json(path, value, pretty=True, backup=False)
                count += 1
            except OSError as e:
                warn(f"Couldn't reformat {path}: {e}")
    return count


def save(path: Path, data) -> None:
    """Saves a pretty, backed-up JSON file, logging (not raising) failures."""
    try:
        write_json(path, data)
    except OSError as e:
        error(f"Couldn't write {path}: {e}")


def read_json(path: Path, default):
    """The JSON stored at `path`, falling back to its `.bak` if it's unreadable (the bad file is
    renamed *.corrupt so it isn't backed up over the good copy)."""
    for candidate in (path, path.with_name(f"{path.name}.bak")):
        if not candidate.is_file():
            continue
        try:
            return json.loads(candidate.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as e:
            is_main = candidate == path
            error(f"Unreadable {candidate.name} ({e}){'; trying its backup' if is_main else ''}")
            if is_main:
                try:
                    os.replace(path, path.with_name(f"{path.name}.corrupt"))
                except OSError:
                    pass
    return default


def read_obj(path: Path) -> dict:
    v = read_json(path, {})
    return v if isinstance(v, dict) else {}


def read_arr(path: Path) -> list:
    v = read_json(path, [])
    return v if isinstance(v, list) else []
