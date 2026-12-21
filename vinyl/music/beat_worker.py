"""Prints the beat length (seconds) of one end of a song, using the Beat This! model. Runs in the experiment's own
Python (ai/beat-this), so Vinyl itself never needs PyTorch.  Usage: beat_worker.py FILE intro|outro SECONDS"""
import subprocess
import sys

import numpy as np
from beat_this.inference import Audio2Beats

path, side, seconds = sys.argv[1], sys.argv[2], sys.argv[3]
seek = ["-sseof", "-" + seconds] if side == "outro" else []
pcm = subprocess.run(["ffmpeg", "-v", "error", *seek, "-i", path, "-t", seconds, "-vn", "-ac", "1", "-ar", "22050",
                      "-f", "f32le", "-"], capture_output=True, check=True).stdout
beats, _ = Audio2Beats(checkpoint_path="small0", device="cpu")(np.frombuffer(pcm, dtype="float32").copy(), 22050)
gaps = np.diff(beats)
beat = float(np.median(gaps)) if len(gaps) >= 4 else 0.0
# No steady beat (a spoken intro, a free piano ending): say so instead of guessing.
if beat and np.mean(np.abs(gaps - beat) < beat * 0.12) < 0.7:
    beat = 0.0
print(round(beat, 3))
