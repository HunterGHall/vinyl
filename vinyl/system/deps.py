"""The command-line tools Vinyl uses to add music: yt-dlp (download) and ffmpeg/ffprobe
(convert and measure). An app started from the Start menu often doesn't have the folders winget
put them in on its PATH, so this looks in the usual places too, and can install what is missing."""

import os
import subprocess
import threading
import time
from pathlib import Path

TOOLS = ("yt-dlp", "ffmpeg", "ffprobe", "deno")  # yt-dlp needs deno for YouTube


def _exe(directory: Path, name: str) -> Path:
    return directory / (f"{name}.exe" if os.name == "nt" else name)


def _is_file(path: Path) -> bool:
    """is_file, but False rather than an error for a path Windows won't follow: after an update
    the app can run under a guard that refuses winget's symlinks (WinError 448)."""
    try:
        return path.is_file()
    except OSError:
        return False


def _has_tool(directory: Path) -> bool:
    return any(_is_file(_exe(directory, t)) for t in TOOLS)


def _scan(directory: Path, depth: int, out: list) -> None:
    """Directories under `directory` (up to `depth` levels) that hold one of the tools."""
    if _has_tool(directory):
        out.append(directory)
    if depth == 0:
        return
    try:
        children = [p for p in directory.iterdir() if p.is_dir()]
    except OSError:
        return
    for child in children:
        _scan(child, depth - 1, out)


def _compute_dirs() -> list:
    out: list = []
    fixed: list = []
    env = os.environ.get
    if env("LOCALAPPDATA"):
        local = Path(env("LOCALAPPDATA"))
        fixed += [local / "Microsoft" / "WinGet" / "Links", local / "Vinyl" / "tools"]
        # winget unpacks portable packages (ffmpeg, yt-dlp) into per-package folders
        try:
            for package in (local / "Microsoft" / "WinGet" / "Packages").iterdir():
                name = package.name.lower()
                if any(t in name for t in ("ffmpeg", "yt-dlp", "yt.dlp", "deno")):
                    _scan(package, 4, out)
        except OSError:
            pass
    if env("ProgramFiles"):
        fixed.append(Path(env("ProgramFiles")) / "ffmpeg" / "bin")
    if env("ProgramData"):
        fixed.append(Path(env("ProgramData")) / "chocolatey" / "bin")
    if env("USERPROFILE"):
        fixed.append(Path(env("USERPROFILE")) / "scoop" / "shims")
    fixed.append(Path(r"C:\ffmpeg\bin"))
    out += [d for d in fixed if _has_tool(d)]
    return list(dict.fromkeys(out))


_cache = {"at": None, "dirs": []}
_cache_lock = threading.Lock()


def _invalidate() -> None:
    with _cache_lock:
        _cache["at"] = None


def extra_dirs() -> list:
    """Extra folders (beyond PATH) that contain the tools, cached for a minute."""
    with _cache_lock:
        if _cache["at"] is None or time.monotonic() - _cache["at"] >= 60:
            _cache.update(at=time.monotonic(), dirs=_compute_dirs())
        return list(_cache["dirs"])


_runs: dict = {}  # path -> (checked at, whether it starts)


def _starts(path: Path) -> bool:
    """Uninstalling Python leaves its yt-dlp.exe behind: a file that exists but only exits with an error."""
    at, good = _runs.get(path, (None, False))
    if at is None or time.monotonic() - at >= 60:
        try:
            good = subprocess.run([str(path), "--version"], capture_output=True, stdin=subprocess.DEVNULL, timeout=30,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode == 0
        except subprocess.TimeoutExpired:
            good = True  # slow to start (antivirus) is not broken
        except OSError:
            good = False
        _runs[path] = (time.monotonic(), good)
    return good


def find(name: str):
    """Where `name` is installed: on PATH, or in one of the usual places."""
    on_path = [Path(d) for d in os.environ.get("PATH", "").split(os.pathsep) if d]
    # A pip-installed tool ("Python3xx\Scripts") stops working when that Python goes, so standalone copies come first.
    for directory in sorted(on_path + extra_dirs(), key=lambda d: d.name.lower() == "scripts"):
        candidate = _exe(directory, name)
        if _is_file(candidate) and (name != "yt-dlp" or _starts(candidate)):
            return candidate
    return None


_state = {"installing": False, "error": None}
_state_lock = threading.Lock()


def _winget(*args) -> bool:
    try:
        return subprocess.run(
            [str(find("winget") or "winget"), *args], capture_output=True, stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).returncode == 0
    except OSError:
        return False


def status() -> dict:
    with _state_lock:
        state = dict(_state)
    return {
        "yt_dlp": find("yt-dlp") is not None,
        "ffmpeg": find("ffmpeg") is not None and find("ffprobe") is not None,
        "winget": find("winget") is not None or _winget("--version"),
        "installing": state["installing"],
        "error": state["error"],
    }


def install() -> bool:
    """Installs whatever is missing with winget, in the background. False if already running."""
    with _state_lock:
        if _state["installing"]:
            return False
        _state.update(installing=True, error=None)

    def work():
        failed = []
        want = [
            ("yt-dlp", "yt-dlp.yt-dlp", find("yt-dlp") is not None),
            ("ffmpeg", "Gyan.FFmpeg", find("ffmpeg") is not None and find("ffprobe") is not None),
        ]
        for label, package, present in want:
            if present:
                continue
            ok = _winget("install", "--id", package, "-e", "--silent", "--accept-package-agreements", "--accept-source-agreements")
            _invalidate()
            if not ok or find(label) is None:
                failed.append(label)
        _invalidate()
        message = None
        if failed:
            package = "Gyan.FFmpeg" if "ffmpeg" in failed else "yt-dlp.yt-dlp"
            message = f"Couldn't install {' and '.join(failed)}. Install it manually (winget install {package})."
        with _state_lock:
            _state.update(installing=False, error=message)

    threading.Thread(target=work, daemon=True).start()
    return True


def friendly(error: str) -> str:
    """Turns the tools' raw failures into something a person can act on."""
    low = error.lower()
    if "ffmpeg" in low and ("not found" in low or "not installed" in low or "ffprobe" in low):
        return "ffmpeg is missing, so Vinyl can't convert the audio. Open Add Music and install it."
    if "couldn't run yt-dlp" in low:
        return "yt-dlp is missing, so Vinyl can't download songs. Open Add Music and install it."
    return error
