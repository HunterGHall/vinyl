"""Opening things outside the app: web links in the default browser, and Vinyl's own folders in
Explorer. Only http(s) links and the two known folders are accepted, never a path or command from
the request, so the page can't use this to run anything else."""

import subprocess
import sys

from ..base.store import paths


def open_url(url: str) -> None:
    web = url.startswith("https://") or url.startswith("http://")
    clean = len(url) <= 2000 and not any(c.isspace() or ord(c) < 32 or ord(c) == 127 or c == '"' for c in url)
    if not web or not clean:
        raise ValueError("Only web links can be opened")
    _launch(url)


def open_folder(which: str) -> None:
    folders = {"data": paths().data, "library": paths().library}
    if which not in folders:
        raise ValueError("Unknown folder")
    _launch(str(folders[which]))


def _launch(target: str) -> None:
    # explorer.exe hands a URL to the default browser and shows a folder; it is not waited on
    program = "explorer" if sys.platform == "win32" else "open" if sys.platform == "darwin" else "xdg-open"
    try:
        subprocess.Popen([program, target])
    except OSError as e:
        raise ValueError(f"Couldn't open it ({e})") from None
