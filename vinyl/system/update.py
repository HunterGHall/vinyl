"""Self-update: the app asks GitHub for the latest release of the repo. When it is newer than
this build, the UI offers to install it: the release's vinyl-setup.exe is downloaded, checked
against GitHub's SHA-256 for the asset, and run (the installer closes this app, replaces it and
starts the new version)."""

import hashlib
import json
import os
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
from pathlib import Path

from .. import VERSION
from ..base import store, util

REPO = "HunterGHall/vinyl"
ASSET = "vinyl-setup.exe"
HEADERS = {"User-Agent": "Vinyl-updater", "Accept": "application/vnd.github+json"}


class UpdateError(Exception):
    pass


def _releases_url() -> str:
    # VINYL_RELEASES_URL lets a test point the updater at a local mock.
    return os.environ.get("VINYL_RELEASES_URL") or f"https://api.github.com/repos/{REPO}/releases/latest"


def parse_version(v: str) -> list:
    """"v1.2.3" / "1.2" -> [1, 2, 3]"""
    parts = []
    for piece in v.strip().lstrip("vV").replace("-", ".").replace("+", ".").split("."):
        if not piece.isdigit():
            break
        parts.append(int(piece))
    return parts


def is_newer(latest: str, current: str) -> bool:
    a, b = parse_version(latest), parse_version(current)
    n = max(len(a), len(b))
    return a + [0] * (n - len(a)) > b + [0] * (n - len(b))


def trusted_download(url: str) -> bool:
    """Only ever download from GitHub itself."""
    if os.environ.get("VINYL_RELEASES_URL"):
        return True  # test mode
    if not url.startswith("https://"):
        return False
    host = url[len("https://"):].split("/", 1)[0]
    return any(host == d or host.endswith(f".{d}") for d in ("github.com", "githubusercontent.com"))


def _get_release(url: str) -> dict:
    try:
        with util.http_open(url, 10, HEADERS) as resp:
            return json.loads(resp.read(2_000_000))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise UpdateError("No release has been published yet.") from None
        raise UpdateError(f"Couldn't check for updates: {e}") from None
    except (OSError, ValueError) as e:
        raise UpdateError(f"Couldn't check for updates: {e}") from None


def current_notes() -> dict:
    """The release notes of the version that is running, for "What's new" after an update."""
    if os.environ.get("VINYL_RELEASES_URL"):
        return {"version": VERSION, "notes": ""}  # test mode: no network
    base = f"https://api.github.com/repos/{REPO}/releases/tags/"
    try:
        release = _get_release(f"{base}v{VERSION}")
    except UpdateError:
        release = _get_release(f"{base}{VERSION}")
    return {"version": VERSION, "notes": release.get("body") or "", "page": release.get("html_url")}


def check() -> dict:
    release = _get_release(_releases_url())
    tag = release.get("tag_name") or ""
    asset = next((a for a in release.get("assets") or [] if a.get("name") == ASSET), None)
    return {
        "current": VERSION,
        "latest": tag.lstrip("vV"),
        "available": bool(tag) and is_newer(tag, VERSION) and asset is not None,
        "notes": release.get("body") or "",
        "page": release.get("html_url"),
        "url": asset.get("browser_download_url") if asset else None,
        "size": asset.get("size") if asset else None,
        "digest": asset.get("digest") if asset else None,
    }


_state = {"status": "idle"}
_state_lock = threading.Lock()


def _set_state(**values) -> None:
    global _state
    with _state_lock:
        _state = values


def status() -> dict:
    with _state_lock:
        return {**_state, "current": VERSION}


def install() -> bool:
    """Downloads the latest installer and runs it. False if one is already running."""
    global _state
    with _state_lock:
        if _state["status"] in ("downloading", "launching"):
            return False
        _state = {"status": "downloading", "done": 0, "total": 0}

    def work():
        try:
            _download_and_run()
        except Exception as e:
            store.error(f"Update failed: {e}")
            _set_state(status="error", error=str(e))

    threading.Thread(target=work, daemon=True).start()
    return True


def launcher_script(pid: int, installer: Path) -> str:
    """A batch file that waits until Vinyl (process `pid`) has really exited, then starts the installer.
    Setup checks for running copies of vinyl.exe right when it starts; started straight away it would
    still find this one, and ask the user to close it."""
    return (
        "@echo off\r\n"
        ":wait\r\n"
        f'tasklist /FI "PID eq {pid}" /NH 2>nul | findstr /C:" {pid} " >nul\r\n'
        "if not errorlevel 1 (\r\n  ping -n 2 127.0.0.1 >nul\r\n  goto wait\r\n)\r\n"
        f'start "" "{installer}" /SILENT /NOCANCEL /CLOSEAPPLICATIONS /RESTARTAPPLICATIONS\r\n'
        '(goto) 2>nul & del "%~f0"\r\n'
    )


def _download_and_run() -> None:
    info = check()
    if not info["available"]:
        raise UpdateError("You already have the latest version.")
    url = info["url"]
    if not url:
        raise UpdateError("The release has no installer.")
    if not trusted_download(url):
        raise UpdateError("Refusing to download from an untrusted address.")
    digest = info["digest"] or ""
    wanted = digest[len("sha256:"):].lower() if digest.startswith("sha256:") else None

    directory = Path(tempfile.gettempdir()) / "vinyl-update"
    directory.mkdir(exist_ok=True)
    path = directory / ASSET
    hasher, done = hashlib.sha256(), 0
    try:
        with util.http_open(url, 900, {"User-Agent": "Vinyl-updater"}) as resp, open(path, "wb") as f:
            total = int(resp.headers.get("Content-Length") or info["size"] or 0)
            while chunk := resp.read(64 * 1024):
                f.write(chunk)
                hasher.update(chunk)
                done += len(chunk)
                _set_state(status="downloading", done=done, total=total)
    except OSError as e:
        raise UpdateError(f"Download failed: {e}") from None
    if wanted and hasher.hexdigest() != wanted:
        path.unlink(missing_ok=True)
        raise UpdateError("The download is corrupt (checksum mismatch). Nothing was installed.")

    _set_state(status="launching")
    try:
        script = directory / "install.cmd"
        script.write_text(launcher_script(os.getpid(), path), encoding="utf-8")
        subprocess.Popen(["cmd", "/c", str(script)], close_fds=True, cwd=str(directory),
                         creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
    except OSError as e:
        raise UpdateError(f"Couldn't start the installer: {e}") from None
    # Give the page a moment to show "installing", then get out of the installer's way.
    time.sleep(1.5)
    os._exit(0)
