"""AI lyric sync, an optional add-on: times each line of a song's lyrics against the actual
audio file. Off until switched on in Settings, which installs what it needs into <home>/ai.

Nothing is retimed on its own: a song is queued when the user asks for it on Now Playing. It is
processed in the background by aisync_worker.py, and the timing is kept beside the cached lyrics. LRCLIB's timing is used wherever the AI's doesn't hold up.
"""

import hashlib
import json
import os
import shutil
import statistics
import subprocess
import sys
import threading
from collections import deque
from pathlib import Path

from .. import library
from ..base import store
from ..base.store import lock, paths
from ..system import deps
from . import lyrics

VERSION = 1  # bump to redo every song after changing how timing is made

# Trusting the result (see `merge`):
AGREE_SECONDS = 1.0  # an AI line this close to LRCLIB's (after the shift) agrees with it
MIN_AGREEMENT = 0.6  # share of lines that must agree, or the whole song keeps LRCLIB's timing
STRAY_SECONDS = 1.5  # a line further off than this...
STRAY_CONFIDENCE = 0.5  # ...and less sure than this, keeps LRCLIB's timing
WILD_SECONDS = 4.0  # further off than this is a mistake however sure the model is
PLAIN_CONFIDENCE = 0.25  # untimed lyrics: nothing to compare with, so ask for this on average

TORCH_INDEX = "https://download.pytorch.org/whl/cu128"


def _home() -> Path:
    return paths().base / "ai"


def _python() -> Path:
    return _home() / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _worker_script() -> Path:
    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        return Path(bundled) / "vinyl" / "music" / "aisync_worker.py"
    return Path(__file__).with_name("aisync_worker.py")


def _env(offline: bool) -> dict:
    """Models are kept inside the add-on folder, so deleting it removes everything."""
    env = {**os.environ, "HF_HOME": str(_home() / "models"), "TORCH_HOME": str(_home() / "models"),
           "PYTHONIOENCODING": "utf-8", "HF_HUB_DISABLE_SYMLINKS": "1", "HF_HUB_DISABLE_SYMLINKS_WARNING": "1"}
    if offline:
        env["HF_HUB_OFFLINE"] = "1"
    return env


_QUIET = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)


def _replace_links() -> None:
    """Turns symlinks among the models into the real files. Windows can refuse to follow them
    (see deps._is_file), and earlier setups saved the models that way."""
    for folder, _, names in os.walk(_home() / "models"):
        for name in names:
            link = Path(folder) / name
            try:
                if link.is_symlink():
                    target = os.readlink(link).removeprefix("\\\\?\\")
                    os.replace(os.path.normpath(os.path.join(folder, target)), link)
            except OSError as e:
                store.warn(f"AI sync couldn't unpack {name}: {e}")


def installed() -> bool:
    return (_home() / "ready").is_file() and _python().is_file()


def enabled() -> bool:
    return installed() and library.load_settings()["ai_sync"] is True


def _has_nvidia() -> bool:
    return shutil.which("nvidia-smi") is not None


def _system_python():
    if not getattr(sys, "frozen", False):
        return sys.executable
    return shutil.which("python") or shutil.which("py")


# ---------------- install ----------------

_state_lock = threading.Lock()
_install = {"installing": False, "step": None, "error": None}


def status() -> dict:
    reason = None
    if not installed():
        if not _has_nvidia():
            reason = "Needs an NVIDIA graphics card."
        elif not _system_python():
            reason = "Needs Python 3.10 or newer installed."
        elif not deps.find("ffmpeg"):
            reason = "Needs ffmpeg. Install it from the Add Music page first."
    with _state_lock:
        state = dict(_install)
    with _queue_lock:
        left = len(_queue) + (1 if _current else 0)
    return {**state, "installed": installed(), "enabled": enabled(), "reason": reason, "remaining": left}


def _run(args: list) -> None:
    done = subprocess.run(args, capture_output=True, stdin=subprocess.DEVNULL, env=_env(False),
                          text=True, encoding="utf-8", errors="replace", creationflags=_QUIET)
    if done.returncode != 0:
        tail = (done.stderr or done.stdout or "").strip().splitlines()
        store.warn("AI sync install: " + " | ".join(tail[-8:]))
        raise RuntimeError(tail[-1] if tail else f"exit code {done.returncode}")


def _step(text: str) -> None:
    with _state_lock:
        _install["step"] = text


def install() -> bool:
    """Builds the add-on's environment in the background and turns it on. False if already busy."""
    with _state_lock:
        if _install["installing"]:
            return False
        _install.update(installing=True, step="Starting", error=None)

    def work():
        error = None
        try:
            (_home() / "ready").unlink(missing_ok=True)
            py = str(_python())
            if not _python().is_file():
                _step("Creating its environment")
                # system packages are visible, so an existing PyTorch isn't downloaded twice
                _run([_system_python(), "-m", "venv", "--system-site-packages", str(_home() / "venv")])
            try:
                _run([py, "-c", "import torch, torchaudio, sys; sys.exit(not torch.cuda.is_available())"])
            except RuntimeError:
                _step("Downloading PyTorch (several GB)")
                _run([py, "-m", "pip", "install", "--ignore-installed", "torch", "torchaudio",
                      "--index-url", TORCH_INDEX])
            _step("Installing the audio tools")
            _run([py, "-m", "pip", "install", "demucs==4.0.1", "transformers"])
            _step("Downloading the models (about 450 MB)")
            _run([py, str(_worker_script()), "--setup"])
            (_home() / "ready").write_text(str(VERSION), encoding="utf-8")
            with lock():
                settings = library.load_settings()
                settings["ai_sync"] = True
                library.save_settings(settings)
        except Exception as e:
            error = f"Couldn't set up AI sync: {e}"
            store.warn(error)
        with _state_lock:
            _install.update(installing=False, step=None, error=error)

    threading.Thread(target=work, daemon=True).start()
    return True


# ---------------- the timing ----------------


def _lines(result: dict) -> list:
    """What there is to align: LRCLIB's timed lines, else the plain words."""
    if result.get("status") != "found":
        return []
    if result.get("synced"):
        return result["synced"]
    return [{"t": None, "text": s.strip()} for s in (result.get("plain") or "").splitlines() if s.strip()]


def _signature(path: Path, lines: list) -> str:
    try:
        size = path.stat().st_size
    except OSError:
        size = 0
    text = json.dumps([VERSION, size, lines], ensure_ascii=False)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def merge(lines: list, starts: list, conf: list):
    """The timed lines to show, from the AI's line starts and LRCLIB's timing where there is one.
    None when the AI's result can't be trusted."""
    timed = [i for i, s in enumerate(starts) if s is not None]
    wordy = sum(1 for line in lines if line["text"])
    if not timed or len(timed) < 0.7 * wordy:  # e.g. lyrics in another alphabet
        return None
    if lines[0]["t"] is None:
        if statistics.mean(conf[i] for i in timed) < PLAIN_CONFIDENCE:
            return None
        out, last = [], 0.0
        for i, line in enumerate(lines):
            last = max(last, starts[i] if starts[i] is not None else last)
            out.append({"t": round(last, 2), "text": line["text"]})
        return out
    shift = statistics.median(starts[i] - lines[i]["t"] for i in timed)
    off = {i: abs(starts[i] - lines[i]["t"] - shift) for i in timed}
    if sum(1 for d in off.values() if d <= AGREE_SECONDS) / len(off) < MIN_AGREEMENT:
        return None
    out, last = [], 0.0
    for i, line in enumerate(lines):
        stray = i in off and (
            off[i] > WILD_SECONDS or (off[i] > STRAY_SECONDS and conf[i] < STRAY_CONFIDENCE))
        t = starts[i] if i in off and not stray else line["t"] + shift
        last = max(last, t)  # lines never run backwards
        out.append({"t": round(last, 2), "text": line["text"]})
    return out


def _cached(path: Path):
    """The song's lyrics cache entry, or None."""
    try:
        entry = json.loads(lyrics.cache_path(path.name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return entry if isinstance(entry, dict) and isinstance(entry.get("result"), dict) else None


def apply(path: Path, result: dict) -> dict:
    """The lyrics result with AI timing in place of LRCLIB's, where the song has been synced.
    `ai` tells the page what to offer; it is absent when AI sync is off or there are no words."""
    lines = _lines(result)
    if not lines or not enabled():
        return result
    ai = (_cached(path) or {}).get("ai")
    if isinstance(ai, dict) and ai.get("sig") == _signature(path, lines):
        if not ai.get("synced"):
            return {**result, "ai": "kept"}
        return {**result, "synced": ai["synced"], "offset": 0, "ai": "used"}
    with _queue_lock:
        if path.name == _current or path.name in _queue:
            return {**result, "ai": "pending"}
    return {**result, "ai": "failed" if path.name in _failed else "ready"}


# ---------------- the queue ----------------

_queue_lock = threading.Lock()
_queue: deque = deque()
_failed: set = set()  # songs whose last try hit an error; they can be asked for again
_current = None
_running = False


def enqueue(track_id: str) -> bool:
    """Times one song in the background. False when AI sync is off."""
    global _running
    if not enabled():
        return False
    with _queue_lock:
        _failed.discard(track_id)
        if track_id == _current or track_id in _queue:
            return True
        _queue.append(track_id)
        if _running:
            return True
        _running = True
    threading.Thread(target=_work, daemon=True).start()
    return True


def _work() -> None:
    """Feeds the worker one song at a time, and closes it (freeing the GPU) when done."""
    global _current, _running
    worker = None
    try:
        while True:
            with _queue_lock:
                _current = _queue.popleft() if _queue and enabled() else None
                if _current is None:
                    _queue.clear()
                    _running = False
                    return
            path = library.safe_track_path(_current)
            entry = _cached(path) if path and path.is_file() else None
            lines = _lines(entry["result"]) if entry else []
            if not lines:
                continue
            if worker is None or worker.poll() is not None:
                worker = _start_worker()
            job = {"path": str(path), "lines": [line["text"] for line in lines]}
            worker.stdin.write(json.dumps(job) + "\n")
            worker.stdin.flush()
            reply = json.loads(worker.stdout.readline())  # an empty line means it died
            if "error" in reply:
                store.warn(f"AI sync failed for {path.name}: {reply['error']}")
                _failed.add(path.name)
            else:
                _save(path, lines, reply)
    except Exception as e:
        store.warn(f"AI sync stopped: {type(e).__name__}: {e}")
        with _queue_lock:
            _failed.update(_queue)
            if _current:
                _failed.add(_current)
            _queue.clear()
            _current, _running = None, False
    finally:
        if worker:
            try:
                worker.stdin.close()
                worker.wait(30)
            except (OSError, subprocess.TimeoutExpired):
                worker.kill()


def _start_worker() -> subprocess.Popen:
    _replace_links()
    with open(_home() / "worker.log", "w", encoding="utf-8") as log:
        return subprocess.Popen(
            [str(_python()), str(_worker_script()), str(deps.find("ffmpeg"))],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, env=_env(True),
            text=True, encoding="utf-8", creationflags=_QUIET,
        )


def _save(path: Path, lines: list, reply: dict) -> None:
    """Keeps the outcome, including "no good" (so the song isn't tried again every start)."""
    synced = merge(lines, reply["starts"], reply["conf"])
    with lock():
        entry = _cached(path)
        if entry is None or _lines(entry["result"]) != lines:
            return  # the lyrics were reloaded or deleted meanwhile
        entry["ai"] = {"sig": _signature(path, lines), "synced": synced}
        store.write_json(lyrics.cache_path(path.name), entry, pretty=True, backup=False)
