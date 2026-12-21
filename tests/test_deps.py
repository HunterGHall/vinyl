import os
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from vinyl.system import deps


class FindTests(unittest.TestCase):
    def test_a_copy_of_yt_dlp_that_does_not_start_is_skipped(self):
        dead, alive = Path("dead"), Path("alive")
        def run(args, **kwargs):
            return subprocess.CompletedProcess(args, 1 if "dead" in args[0] else 0)
        with mock.patch.dict(os.environ, {"PATH": os.pathsep.join([str(dead), str(alive)])}), \
                mock.patch.object(deps, "extra_dirs", return_value=[]), mock.patch.object(deps, "_is_file", return_value=True), \
                mock.patch.object(deps, "_runs", {}), mock.patch.object(deps.subprocess, "run", side_effect=run):
            self.assertEqual(deps.find("yt-dlp").parent, alive)


if __name__ == "__main__":
    unittest.main()
