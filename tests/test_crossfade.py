import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from vinyl.music import crossfade


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class CrossfadeProfileTest(unittest.TestCase):
    def test_every_level_reads_both_ends(self):
        with tempfile.TemporaryDirectory() as folder:
            song = Path(folder) / "tone.wav"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=30", str(song)], check=True)
            for level in crossfade.LEVELS:
                for side in ("intro", "outro"):
                    result = crossfade.profile(song, level, side)
                    self.assertGreater(result["strength"], 0.9, (level, side))


if __name__ == "__main__":
    unittest.main()
