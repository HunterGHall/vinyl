"""Small helpers: text munging, HTTP with retries, subprocess setup."""

import os
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import store

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
BAD_FILENAME_CHARS = re.compile(r'[\\/:*?"<>|]')


def quote(s: str) -> str:
    """Everything except letters, digits and -._~/ is escaped."""
    return urllib.parse.quote(s, safe="/")


def quote_all(s: str) -> str:
    """Like quote but / is escaped too (for query-string values)."""
    return urllib.parse.quote(s, safe="")


def unquote(s: str) -> str:
    return urllib.parse.unquote(s)


def words(s: str) -> str:
    """Letters and digits only, lower-cased - to tell punctuation changes from real ones."""
    return "".join(c.lower() for c in s if c.isalnum())


def sanitize_filename(name: str) -> str:
    s = BAD_FILENAME_CHARS.sub("_", name).strip()
    return s or "track"


def clip(s: str, n: int) -> str:
    return s[:n]


def is_spotify_url(url: str) -> bool:
    return "spotify.com" in url or url.startswith("spotify:")


def is_spotify_playlist_url(url: str) -> bool:
    return is_spotify_url(url) and "/playlist/" in url


# ---------------- subprocesses ----------------

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _env() -> dict:
    from ..system import deps  # late: deps also uses this module

    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    # yt-dlp and ffmpeg are often installed where an app started from the Start menu doesn't
    # look (winget's folders, Chocolatey, Scoop...), so add the places that hold them.
    extra = [str(d) for d in deps.extra_dirs()]
    if extra:
        current = env.get("PATH", "").split(os.pathsep)
        env["PATH"] = os.pathsep.join(current + [d for d in extra if d not in current])
    deno = deps.find("deno")
    if deno:  # first, so yt-dlp doesn't pick a winget symlink Windows may refuse to follow
        env["PATH"] = str(deno.parent) + os.pathsep + env.get("PATH", "")
    return env


def _resolve(program: str) -> str:
    """Windows looks a bare program name up on *our* PATH, not the child's, so find it here."""
    from ..system import deps

    if os.path.dirname(program):
        return program
    found = deps.find(program)
    return str(found) if found else program


def popen(args, **kwargs) -> subprocess.Popen:
    """A subprocess that won't flash a console window on Windows. Raises OSError if missing."""
    args = [str(a) for a in args]
    args[0] = _resolve(args[0])
    kwargs.setdefault("stdin", subprocess.DEVNULL)
    return subprocess.Popen(args, env=_env(), creationflags=NO_WINDOW, **kwargs)


def run(args, **kwargs) -> subprocess.CompletedProcess:
    """Runs a program to the end, capturing its output as bytes."""
    args = [str(a) for a in args]
    args[0] = _resolve(args[0])
    kwargs.setdefault("stdin", subprocess.DEVNULL)
    return subprocess.run(args, env=_env(), creationflags=NO_WINDOW, capture_output=True, **kwargs)


# ---------------- HTTP ----------------

RETRY_CODES = {429, 500, 502, 503, 504}


class HttpError(Exception):
    def __init__(self, message: str, code: int = 0):
        super().__init__(message)
        self.code = code


def http_open(url: str, timeout: float, headers: dict | None = None):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    return urllib.request.urlopen(request, timeout=timeout)


def http_get(url: str, timeout: float = 15, retries: int = 1) -> bytes:
    """GET with a few retries and backoff for the hiccups that are normal on the open web."""
    last = "request failed"
    for attempt in range(retries):
        try:
            with http_open(url, timeout, {"Accept-Language": "en"}) as resp:
                return resp.read(50_000_000)
        except urllib.error.HTTPError as e:
            if e.code not in RETRY_CODES:
                raise HttpError(f"HTTP Error {e.code}", e.code) from None
            last = f"HTTP Error {e.code}"
        except (OSError, ValueError) as e:
            last = str(e)
        if attempt + 1 < retries:
            time.sleep(1.5 * (1 << attempt))
    raise HttpError(last)


def http_get_text(url: str, timeout: float = 15, retries: int = 1) -> str:
    return http_get(url, timeout, retries).decode("utf-8", "replace")


def download_image(url: str, dest: Path) -> None:
    """Best-effort - cover art is a nice-to-have, never fails the download."""
    try:
        data = http_get(url, 15, 1)
    except HttpError as e:
        store.warn(f"Couldn't download cover image: {e}")
        return
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    except OSError as e:
        store.warn(f"Couldn't save cover image: {e}")
