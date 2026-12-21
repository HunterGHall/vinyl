"""AI lyric sync, an optional add-on: times each line of a song's lyrics against the actual
audio file. Off until switched on in Settings, which installs what it needs into <home>/ai.

Nothing is retimed on its own: a song is queued when the user asks for it on Now Playing. It is
processed in the background by aisync_worker.py, and the timing is kept beside the cached lyrics. LRCLIB's timing is used wherever the AI's doesn't hold up.
"""

import hashlib
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import threading
from collections import deque
from pathlib import Path

from .. import library
from ..base import store, util
from ..base.store import lock, paths
from ..system import deps, python
from . import lyrics

VERSION = 1  # bump to redo every song after changing how timing is made

# Trusting the result (see `merge`):
AGREE_SECONDS = 1.0  # an AI line this close to LRCLIB's (after the shift) agrees with it
MIN_AGREEMENT = 0.6  # share of lines that must agree, or the whole song keeps LRCLIB's timing
STRAY_SECONDS = 1.5  # a line further off than this...
STRAY_CONFIDENCE = 0.5  # ...and less sure than this, keeps LRCLIB's timing
WILD_SECONDS = 4.0  # further off than this is a mistake however sure the model is
PLAIN_CONFIDENCE = 0.25  # untimed lyrics: nothing to compare with, so ask for this on average
MAX_LINE_SECONDS = 15.0  # no sung line lasts longer; word times that say otherwise are a mistake

TORCH_INDEX = "https://download.pytorch.org/whl/cu128"

# ---------------- quality levels ----------------
# How advanced the AI is. Bigger models time the words more accurately, take longer and need more video
# memory (VRAM). "fast" is what the add-on always used. The models themselves are named in aisync_worker.py.
LEVELS = [
    {"id": "fast", "label": "Fast", "download": "included", "vram_mb": 4000, "ram_gb": 8,
     "note": "Quickest. Fine for clearly sung songs."},
    {"id": "better", "label": "Better", "download": "about 1.3 GB more", "vram_mb": 6000, "ram_gb": 8,
     "note": "A larger model that hears the words much more reliably. A little slower."},
    {"id": "best", "label": "Best", "download": "about 1.7 GB more", "vram_mb": 10000, "ram_gb": 16,
     "note": "Also separates the vocals more carefully, which helps with loud mixes. Several times slower."},
    {"id": "ultra", "label": "Ultra", "download": "about 1.2 GB more than Best", "vram_mb": 12000,
     "ram_gb": 16, "auto": False,
     "note": "Best's models plus a second one that votes on every sound, and the lyrics light up syllable by syllable. The smartest and the slowest."},
]
SAME_MODELS: dict = {}  # levels that share their downloads (each level's marker is its own)
LEVEL_IDS = [level["id"] for level in LEVELS]
DEFAULT_LEVEL = "fast"


def recommend(vram_mb, ram_gb) -> str:
    """The most advanced level this computer runs comfortably. Unknown hardware gets the safe one."""
    best = DEFAULT_LEVEL
    for level in LEVELS:
        if level.get("auto", True) and vram_mb and vram_mb >= level["vram_mb"] and (not ram_gb or ram_gb >= level["ram_gb"]):
            best = level["id"]
    return best


_hardware_cache: dict = {}


def hardware() -> dict:
    """The graphics card's name and video memory, and the computer's memory. Empty values when unknown."""
    if _hardware_cache:
        return _hardware_cache
    gpu, vram_mb, ram_gb = "", 0, 0
    smi = shutil.which("nvidia-smi")
    if smi:
        try:
            out = subprocess.run([smi, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            name, _, mem = out.strip().splitlines()[0].rpartition(",")
            gpu, vram_mb = name.strip(), int(float(mem))
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            pass
    if os.name == "nt":
        try:
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                            ("free", ctypes.c_ulonglong), ("pt", ctypes.c_ulonglong), ("pf", ctypes.c_ulonglong),
                            ("vt", ctypes.c_ulonglong), ("vf", ctypes.c_ulonglong), ("ef", ctypes.c_ulonglong)]

            s = Status(length=ctypes.sizeof(Status))
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)):
                ram_gb = round(s.total / 2**30)
        except (OSError, AttributeError):
            pass
    _hardware_cache.update(gpu=gpu, vram_mb=vram_mb, ram_gb=ram_gb)
    return _hardware_cache


def quality() -> str:
    level = library.load_settings().get("ai_quality")
    return level if level in LEVEL_IDS else DEFAULT_LEVEL


def _rank(level) -> int:
    return LEVEL_IDS.index(level) if level in LEVEL_IDS else 0  # songs synced before levels existed were "fast"


def downloaded(level: str) -> bool:
    """The models for this level are on disk. "fast" comes with the add-on itself."""
    return installed() and (level == DEFAULT_LEVEL or any((_home() / "levels" / name).is_file() for name in (level, SAME_MODELS.get(level))
                                                          if name))


def _home() -> Path:
    return paths().base / "ai"


def _python() -> Path:
    return _home() / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _worker_script() -> Path:
    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        return Path(bundled) / "vinyl" / "music" / "aisync_worker.py"
    return Path(__file__).with_name("aisync_worker.py")


def _env(offline: bool, level: str = None) -> dict:
    """Models are kept inside the add-on folder, so deleting it removes everything."""
    env = {**os.environ, "VINYL_AI_QUALITY": level or quality(), "HF_HOME": str(_home() / "models"), "TORCH_HOME": str(_home() / "models"),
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


def _venv_works() -> bool:
    """False for an environment whose Python has since been uninstalled: its python.exe is still there, but dead."""
    try:
        config = (_home() / "venv" / "pyvenv.cfg").read_text(encoding="utf-8")
    except OSError:
        return _python().is_file()
    home = next((line.partition("=")[2].strip() for line in config.splitlines() if line.partition("=")[0].strip() == "home"), "")
    return _python().is_file() and (not home or Path(home).is_dir() and any(Path(home).glob("python*")))


def installed() -> bool:
    return (_home() / "ready").is_file() and _venv_works()


def enabled() -> bool:
    return installed() and library.load_settings()["ai_sync"] is True


def _has_nvidia() -> bool:
    return shutil.which("nvidia-smi") is not None


def _base_python() -> str:
    """The Python the environment is built from: our own private copy on Windows, so none has to be installed."""
    if os.name == "nt":
        _step(f"Downloading Python (about {python.SIZE_MB} MB)")
        return str(python.fetch(_home() / "python"))
    return sys.executable if not getattr(sys, "frozen", False) else shutil.which("python3")


# ---------------- install ----------------

_state_lock = threading.Lock()
_install = {"installing": False, "step": None, "error": None}


def without_words() -> list:
    """Songs the AI has timed, line by line, that have no word times yet."""
    out = []
    for path in library.find_track_paths():
        entry = _cached(path)
        ai = entry.get("ai") if entry else None
        synced = ai.get("synced") if isinstance(ai, dict) else None
        if synced and not any(line.get("w") for line in synced):
            out.append(path.name)
    return out


def below_quality() -> list:
    """Songs the AI timed at a lower level than the one chosen now."""
    current, out = _rank(quality()), []
    for path in library.find_track_paths():
        entry = _cached(path)
        ai = entry.get("ai") if entry else None
        if isinstance(ai, dict) and ai.get("synced") and _rank(ai.get("q")) < current:
            out.append(path.name)
    return out


def enqueue_retime() -> int:
    names = below_quality() if enabled() else []
    for name in names:
        enqueue(name)
    return len(names)


def set_quality(level: str) -> str:
    """Chooses the level. Returns "set" at once when its models are on disk, "downloading" when they are
    fetched first (in the background, then it is chosen), or "busy" when something else is installing."""
    if level not in LEVEL_IDS:
        raise ValueError("Unknown quality level")
    if not installed():
        raise ValueError("Download AI lyric sync first")

    def choose():
        with lock():
            settings = library.load_settings()
            settings["ai_quality"] = level
            library.save_settings(settings)

    if downloaded(level):
        choose()
        return "set"
    with _state_lock:
        if _install["installing"]:
            return "busy"
        _install.update(installing=True, step=f"Downloading the {level} models", error=None)

    def work():
        error = None
        try:
            done = subprocess.run([str(_python()), str(_worker_script()), "--setup"], capture_output=True,
                                  stdin=subprocess.DEVNULL, env=_env(False, level), text=True,
                                  encoding="utf-8", errors="replace", creationflags=_QUIET)
            if done.returncode != 0:
                tail = (done.stderr or done.stdout or "").strip().splitlines()
                store.warn("AI quality download: " + " | ".join(tail[-8:]))
                raise RuntimeError(tail[-1] if tail else f"exit code {done.returncode}")
            (_home() / "levels").mkdir(exist_ok=True)
            for name in (level, SAME_MODELS.get(level)):
                if name:
                    (_home() / "levels" / name).write_text("1", encoding="utf-8")
            choose()
        except Exception as e:
            error = f"Couldn't download the {level} models: {e}"
            store.warn(error)
        with _state_lock:
            _install.update(installing=False, step=None, error=error)

    threading.Thread(target=work, daemon=True).start()
    return "downloading"


def enqueue_words() -> int:
    """Times every such song again, this time with word times. Returns how many were queued."""
    names = without_words() if enabled() else []
    for name in names:
        enqueue(name)
    return len(names)


def status() -> dict:
    reason = None
    if not installed():
        if not _has_nvidia():
            reason = "Needs an NVIDIA graphics card."
        elif not deps.find("ffmpeg"):
            reason = "Needs ffmpeg. Install it from the Add Music page first."
    with _state_lock:
        state = dict(_install)
    with _queue_lock:
        left = len(_queue) + (1 if _current else 0)
    hw = hardware()
    on = installed()
    return {**state, "installed": on, "enabled": enabled(), "reason": reason, "remaining": left,
            "unworded": len(without_words()) if enabled() else 0,
            "quality": quality(), "recommended": recommend(hw["vram_mb"], hw["ram_gb"]), "hardware": hw,
            "levels": [{**level, "downloaded": downloaded(level["id"])} for level in LEVELS],
            "retime": len(below_quality()) if enabled() else 0}


def beat_python():
    """The add-on's Python if it can run the beat model, else None."""
    packages = _home() / "venv" / ("Lib/site-packages" if os.name == "nt" else "lib")
    return _python() if installed() and any(packages.glob("**/beat_this")) else None


def models_dir() -> Path:
    return _home() / "models"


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
            if not _venv_works():
                shutil.rmtree(_home() / "venv", ignore_errors=True)
                base = _base_python()
                _step("Creating its environment")
                _run([base, "-m", "venv", str(_home() / "venv")])
            try:
                _run([py, "-c", "import torch, torchaudio, sys; sys.exit(not torch.cuda.is_available())"])
            except RuntimeError:
                _step("Downloading PyTorch (several GB)")
                _run([py, "-m", "pip", "install", "--ignore-installed", "torch", "torchaudio",
                      "--index-url", TORCH_INDEX])
            _step("Installing the audio tools")
            _run([py, "-m", "pip", "install", "demucs==4.0.1", "transformers"])
            _step("Installing the beat finder")
            try:  # only Ultra crossfade uses it, so lyric timing still installs without it
                _run([py, "-m", "pip", "install", "beat-this", "tqdm", "einops", "soxr", "rotary-embedding-torch"])
            except RuntimeError as e:
                store.warn(f"The beat finder didn't install: {e}")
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


def word_times(row, t: float):
    """One time per word of a line, from the AI's: gaps filled in and never going backwards, and none before the
    line's own start. None when too few words were heard, or the line would run implausibly long."""
    if not row or sum(1 for x in row if x is not None) < 0.6 * len(row):
        return None
    out, last = [], t
    for x in row:
        last = max(last, x if x is not None else last)
        out.append(round(last, 2))
    return out if out[-1] - t <= MAX_LINE_SECONDS else None


def letter_times(rows, t: float):
    """Per whitespace-separated word, a time for each of its letters (gaps filled in, never going backwards,
    none before the line starts), or None for a word whose letters mostly weren't heard. None for the line
    when no word has any."""
    out, last = [], t
    for row in rows or []:
        if not row or sum(1 for x in row if x is not None) < 0.6 * len(row):
            out.append(None)
            continue
        times = []
        for x in row:
            last = max(last, x if x is not None else last)
            times.append(round(last, 2))
        out.append(times)
    return out if any(out) and (not out[-1] or out[-1][-1] - t <= MAX_LINE_SECONDS) else None


def merge(lines: list, starts: list, conf: list, words: list = None, letters: list = None):
    """The timed lines to show, from the AI's line starts and LRCLIB's timing where there is one.
    Lines timed by the AI also get `w`, when its word times are there. None when the AI's result can't be trusted."""
    def with_words(i: int, line: dict) -> dict:
        row = word_times(words[i], line["t"]) if words and i < len(words) else None
        if not row:
            return line
        by_letter = letter_times(letters[i], line["t"]) if letters and i < len(letters) else None
        return {**line, "w": row, **({"c": by_letter} if by_letter else {})}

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
            entry = {"t": round(last, 2), "text": line["text"]}
            out.append(with_words(i, entry) if starts[i] is not None else entry)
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
        entry = {"t": round(last, 2), "text": line["text"]}
        out.append(with_words(i, entry) if i in off and not stray else entry)
    return out


def _cached(path: Path):
    """The song's lyrics cache entry, or None."""
    try:
        entry = json.loads(lyrics.cache_path(path.name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return entry if isinstance(entry, dict) and isinstance(entry.get("result"), dict) else None


# ---------------- songs with no lyrics ----------------

EDIT_RE = re.compile(r"(?i)\b(?:slowed(?:\s+down)?|sped[\s-]*up|speed[\s-]*up|nightcore|daycore|reverb(?:ed)?)\b")
MIN_SPEED, MAX_SPEED = 0.6, 1.7  # file length over the original's
HEARD_OVERLAP = 0.4  # share of the words heard that a song found by ear must contain
MAX_CANDIDATES = 3


def original_names(title: str, artist: str) -> list:
    """(title, artist) guesses for the song an upload really is, best first."""
    def plain(text: str) -> str:
        return " ".join(EDIT_RE.sub(" ", lyrics.clean_title(text)).split()).strip(" -+&,|_")

    name, first = plain(title), lyrics.first_artist(artist)
    guesses = [(name, first)]
    if " - " in name:  # "Artist - Title" filed under the uploader, or the other way round
        left, _, right = name.partition(" - ")
        guesses = [(right.strip(), lyrics.first_artist(left)), (left.strip(), lyrics.first_artist(right)), *guesses]
    guesses += [(t, "") for t, _ in guesses]  # any artist: the audio decides
    if " x " in name.lower():  # a mashup: try each half
        guesses += [(part.strip(), "") for part in re.split(r"(?i)\s+x\s+", name)]
    return [g for g in dict.fromkeys(guesses) if g[0]]


def phrases_heard(heard: list) -> list:
    """Short phrases worth trying as a song title: a hook is usually sung over and over."""
    counts: dict = {}
    for line in heard:
        for part in re.split(r"[,.!?;()]+", line.lower()):
            words = part.split()
            for size in (2, 3, 4):
                for i in range(len(words) - size + 1):
                    phrase = " ".join(words[i:i + size])
                    counts[phrase] = counts.get(phrase, 0) + 1
    repeated = [p for p in counts if counts[p] > 1]
    return sorted(repeated, key=lambda p: (-counts[p], -len(p)))[:6]


def overlap(heard: list, words: str) -> float:
    """How much of what was heard is in these lyrics (short words say nothing)."""
    said = {w for w in re.findall(r"[a-z']{4,}", " ".join(heard).lower())}
    sung = set(re.findall(r"[a-z']{4,}", words.lower()))
    return len(said & sung) / len(said) if len(said) >= 8 else 0.0


def _timed_for(path: Path, entry: dict):
    """A LRCLIB entry's lines, stretched to this file, as (lines, speed)."""
    length, original = library.track_duration(path), lyrics._duration(entry)
    speed = 1.0
    if EDIT_RE.search(path.stem) and length > 0 and original > 0:
        if MIN_SPEED <= length / original <= MAX_SPEED:
            speed = length / original
    if entry.get("syncedLyrics"):
        lines = [{"t": line["t"] * speed, "text": line["text"]} for line in lyrics.parse_lrc(entry["syncedLyrics"])]
    else:
        lines = [{"t": None, "text": s.strip()} for s in (entry.get("plainLyrics") or "").splitlines() if s.strip()]
    return lines, speed


def speed_of(path: Path, result: dict) -> float:
    """How much longer a slowed (or shorter a sped-up) file is than the song its lyrics are for."""
    original = (result.get("match") or {}).get("duration")
    length = library.track_duration(path)
    if not EDIT_RE.search(path.stem) or not original or length <= 0:
        return 1.0
    ratio = length / original
    return ratio if MIN_SPEED <= ratio <= MAX_SPEED and abs(ratio - 1) > 0.03 else 1.0


def candidates_by_name(path: Path) -> list:
    """LRCLIB entries under the names this file might really go by, whatever their length, as
    (entry, whether the artist matched too)."""
    out: list = []
    for name, who in original_names(*library.name_fields(path, library.load_meta())):
        query = {"track_name": name, **({"artist_name": who} if who else {})}
        found = lyrics.pick(lyrics._search(query), [name], [who], 0)
        if found and found[0] not in [e for e, _ in out]:
            out.append((found[0], bool(who)))
        if len(out) >= MAX_CANDIDATES:
            break
    return out


def candidates_by_ear(path: Path, heard: list) -> list:
    """Entries found from what the model heard: the likely titles are searched, and only songs
    containing what was sung are kept, best first."""
    guesses = [t for t, _ in original_names(*library.name_fields(path, library.load_meta()))]
    scored: dict = {}
    for query in dict.fromkeys(guesses[:2] + phrases_heard(heard)):
        for entry in lyrics._search({"q": query}):
            words = entry.get("plainLyrics") or entry.get("syncedLyrics") if isinstance(entry, dict) else None
            if words:
                score = overlap(heard, words)
                key = (entry.get("trackName"), entry.get("artistName"))
                if score >= HEARD_OVERLAP and score > scored.get(key, (0.0, None))[0]:
                    scored[key] = (score, entry)
    return [e for _, e in sorted(scored.values(), key=lambda x: -x[0])][:MAX_CANDIDATES]


def _find_lyrics(path: Path, ask) -> None:
    """Looks for the song's real lyrics under other names, and keeps the first the audio agrees
    with. Nothing is ever written by the model."""
    def fits(entries: list) -> bool:
        for entry in entries:
            lines, speed = _timed_for(path, entry)
            if not lines:
                continue
            reply = ask({"path": str(path), "lines": [line["text"] for line in lines], "speed": speed})
            if "error" in reply:
                raise RuntimeError(reply["error"])
            synced = merge(lines, reply["starts"], reply["conf"], reply.get("words"), reply.get("letters"))
            if synced:
                _save_found(path, synced, "ai-found")
                return True
        return False

    named = candidates_by_name(path)
    if fits([entry for entry, _ in named]):
        return
    # Right title and artist, but the audio couldn't confirm the timing (hazy vocals, often):
    # the original's timing stretched to this file still beats having nothing.
    for entry, artist_matched in named:
        if artist_matched and entry.get("syncedLyrics"):
            lines, _ = _timed_for(path, entry)
            if lines:
                _save_found(path, [{"t": round(line["t"], 2), "text": line["text"]} for line in lines], "ai-estimated")
                return
    speed = 1.0
    if re.search(r"(?i)slowed|daycore", path.stem):
        speed = 0.85  # the usual slowing, undone so the model hears it better
    elif re.search(r"(?i)sped|speed|nightcore", path.stem):
        speed = 1.2
    reply = ask({"path": str(path), "transcribe": True, "speed": 1 / speed if speed != 1.0 else 1.0})
    if "error" in reply:
        raise RuntimeError(reply["error"])
    if not fits(candidates_by_ear(path, reply["heard"])):
        _save_found(path, None, "")


def _save_found(path: Path, synced, source: str) -> None:
    with lock():
        entry = _cached(path)
        if entry is None or entry["result"].get("status") != "none":
            return
        if synced:
            entry["result"] = {"status": "found", "synced": synced, "timing": "exact", "source": source,
                               "plain": "\n".join(line["text"] for line in synced)}
            entry["ai"] = {"sig": _signature(path, synced), "synced": synced, "q": quality()}
        else:
            entry["searched"] = VERSION  # don't offer it again
        store.write_json(lyrics.cache_path(path.name), entry, pretty=True, backup=False)


def apply(path: Path, result: dict) -> dict:
    """The lyrics result with AI timing in place of LRCLIB's, where the song has been synced.
    `ai` tells the page what to offer; it is absent when AI sync is off or there are no words."""
    lines = _lines(result)
    missing = result.get("status") == "none"
    if not (lines or missing) or not enabled():
        return result
    entry = _cached(path) or {}
    if missing and entry.get("searched") == VERSION:
        return {**result, "ai": "nothing"}
    ai = entry.get("ai")
    with _queue_lock:
        queued = path.name == _current or path.name in _queue
    if lines and isinstance(ai, dict) and ai.get("sig") == _signature(path, lines):
        if not ai.get("synced"):
            return {**result, "ai": "pending" if queued else "kept"}
        # a song being timed again (for word times) still shows its current timing, and says it is busy
        return {**result, "synced": ai["synced"], "offset": 0, "ai": "pending" if queued else "used",
                "words": any(line.get("w") for line in ai["synced"]),
                "better": _rank(ai.get("q")) < _rank(quality())}
    if queued:
        return {**result, "ai": "pending"}
    return {**result, "ai": "failed" if path.name in _failed else "ready"}


# ---------------- the queue ----------------

_queue_lock = threading.Lock()
_queue: deque = deque()
_failed: set = set()  # songs whose last try hit an error; they can be asked for again
_current = None
_running = False


def busy() -> bool:
    """True while lyrics are being timed (other heavy work waits its turn)."""
    return _running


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
    worker = worker_level = None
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
            if entry is None:
                continue

            def ask(job: dict) -> dict:
                nonlocal worker, worker_level
                if worker is not None and worker_level != quality():  # the level was changed meanwhile
                    worker.stdin.close()
                    worker.wait(30)
                    worker = None
                if worker is None or worker.poll() is not None:
                    worker, worker_level = _start_worker(), quality()
                worker.stdin.write(json.dumps(job) + "\n")
                worker.stdin.flush()
                return json.loads(worker.stdout.readline())  # an empty line means it died

            try:
                lines = _lines(entry["result"])
                if lines:
                    speed = speed_of(path, entry["result"])
                    reply = ask({"path": str(path), "lines": [line["text"] for line in lines], "speed": speed})
                    if "error" in reply:
                        raise RuntimeError(reply["error"])
                    _save(path, lines, reply, speed)
                elif entry["result"].get("status") == "none":
                    _find_lyrics(path, ask)
            except (RuntimeError, util.HttpError, OSError) as e:  # this song only
                if worker is not None and worker.poll() is not None:
                    raise
                store.warn(f"AI sync failed for {path.name}: {e}")
                _failed.add(path.name)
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
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, env=_env(False),  # the speech model is fetched the first time it's needed

            text=True, encoding="utf-8", creationflags=_QUIET,
        )


def _save(path: Path, lines: list, reply: dict, speed: float = 1.0) -> None:
    """Keeps the outcome, including "no good" (so the song isn't tried again every start)."""
    stretched = [{**line, "t": None if line["t"] is None else line["t"] * speed} for line in lines]
    synced = merge(stretched, reply["starts"], reply["conf"], reply.get("words"), reply.get("letters"))
    with lock():
        entry = _cached(path)
        if entry is None or _lines(entry["result"]) != lines:
            return  # the lyrics were reloaded or deleted meanwhile
        entry["ai"] = {"sig": _signature(path, lines), "synced": synced, "q": reply.get("q") or quality()}
        store.write_json(lyrics.cache_path(path.name), entry, pretty=True, backup=False)
