import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from vinyl.base import db, store
from vinyl.music import aisync, crossfade


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class CrossfadeProfileTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="vinyl-test-"))
        os.environ["MUSIC_HOME"] = str(self.home)
        store.reset_paths()
        db.reset()
        self.song = self.home / "tone.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=30", str(self.song)], check=True)

    def tearDown(self):
        db.reset()
        shutil.rmtree(self.home, ignore_errors=True)
        os.environ.pop("MUSIC_HOME", None)
        store.reset_paths()

    def test_every_level_reads_both_ends(self):
        for level in crossfade.LEVELS:
            for side in ("intro", "outro"):
                result = crossfade.profile(self.song, level, side)
                self.assertGreater(result["strength"], 0.9, (level, side))

    def test_results_are_saved(self):
        first = crossfade.profile(self.song, "fast", "intro")
        db.reset()  # as after a restart
        with mock.patch.object(crossfade, "_read", side_effect=AssertionError("analysed again")):
            self.assertEqual(crossfade.profile(self.song, "fast", "intro"), first)

    def test_analysis_waits_for_lyric_timing(self):
        with mock.patch.object(aisync, "busy", return_value=True):
            self.assertEqual(crossfade.profile(self.song, "fast", "intro"), {})


if __name__ == "__main__":
    unittest.main()
