"""A private copy of Python for the optional AI add-on, so nobody has to install Python to use it.

It is the Python Software Foundation's own "python" package from NuGet (a plain zip), checked against the hash NuGet
publishes for it and unpacked into the add-on's folder, where deleting that folder removes it."""
import base64
import hashlib
import shutil
import urllib.request
import zipfile
from pathlib import Path

VERSION = "3.12.10"
URL = f"https://api.nuget.org/v3-flatcontainer/python/{VERSION}/python.{VERSION}.nupkg"
SHA512 = "u9pNz2iKlCEbYtUJaKkbOPMF0LjR7NkCafdKhvigpPzrt8oWKgdTpHaR6z3wyWQAm9PYGUxv0Zr66NX9AeHMDw=="
SIZE_MB = 15


def fetch(folder: Path) -> Path:
    """python.exe under `folder`, downloading it the first time. Raises OSError if it can't be had."""
    python = folder / "python.exe"
    if (folder / "complete").is_file() and python.is_file():
        return python
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True, exist_ok=True)
    package = folder / "python.nupkg"
    digest = hashlib.sha512()
    with urllib.request.urlopen(URL, timeout=60) as response, open(package, "wb") as out:
        while chunk := response.read(1 << 16):
            digest.update(chunk)
            out.write(chunk)
    if base64.b64encode(digest.digest()).decode() != SHA512:
        package.unlink()
        raise OSError("The Python download didn't match its published checksum")
    with zipfile.ZipFile(package) as archive:
        for name in archive.namelist():
            if not name.startswith("tools/") or name.endswith("/"):
                continue
            target = (folder / name.removeprefix("tools/")).resolve()
            if not target.is_relative_to(folder.resolve()):
                raise OSError("The Python download holds a path outside its folder")
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(name) as source, open(target, "wb") as out:
                shutil.copyfileobj(source, out)
    package.unlink()
    (folder / "complete").write_text(VERSION, encoding="utf-8")
    return python
