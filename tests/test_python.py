import base64
import hashlib
import io
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from vinyl.music import aisync
from vinyl.system import python


def package(files: dict) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return out.getvalue()


class PrivatePythonTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="vinyl-test-"))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)

    def fetch(self, data: bytes, published: bytes = None):
        digest = base64.b64encode(hashlib.sha512(published or data).digest()).decode()
        with mock.patch.object(python, "SHA512", digest), \
                mock.patch.object(python.urllib.request, "urlopen", return_value=io.BytesIO(data)):
            return python.fetch(self.home / "python")

    def test_only_the_python_files_are_unpacked(self):
        found = self.fetch(package({"tools/python.exe": "x", "tools/Lib/os.py": "y", "python.nuspec": "z"}))
        self.assertTrue(found.is_file() and (self.home / "python" / "Lib" / "os.py").is_file())
        self.assertFalse((self.home / "python" / "python.nuspec").exists())

    def test_a_download_that_does_not_match_is_refused(self):
        with self.assertRaises(OSError):
            self.fetch(package({"tools/python.exe": "x"}), published=b"something else")
        self.assertFalse((self.home / "python" / "python.exe").exists())

    def test_an_environment_whose_python_was_uninstalled_counts_as_missing(self):
        venv = self.home / "venv"
        venv.mkdir()
        (venv / "python.exe").write_text("x")
        with mock.patch.object(aisync, "_home", return_value=self.home), \
                mock.patch.object(aisync, "_python", return_value=venv / "python.exe"):
            (venv / "pyvenv.cfg").write_text(f"home = {self.home / 'gone'}\n")
            self.assertFalse(aisync._venv_works())
            (venv / "pyvenv.cfg").write_text(f"home = {venv}\n")
            self.assertTrue(aisync._venv_works())


if __name__ == "__main__":
    unittest.main()
