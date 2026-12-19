import unittest
from pathlib import Path

from vinyl.system import update


class LauncherTests(unittest.TestCase):
    def test_waits_for_the_app_then_starts_the_installer(self):
        text = update.launcher_script(4321, Path(r"C:\Temp\vinyl-setup.exe"))
        self.assertLess(text.index('"PID eq 4321"'), text.index("vinyl-setup.exe"))
        self.assertIn("goto wait", text)
        self.assertIn("/SILENT", text)
        self.assertIn("/CLOSEAPPLICATIONS", text)
        self.assertIn('findstr /C:" 4321 "', text)


if __name__ == "__main__":
    unittest.main()
