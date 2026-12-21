"""Small, CPU-only profiles of the two ends of a local track."""
import array
import functools
import math
import subprocess
import sys
import threading

from ..base import util

# Window length, envelope resolution, and PCM sample rate.
LEVELS = {"fast": (6, 0.20, 4000), "better": (10, 0.10, 6000),
          "best": (16, 0.05, 8000), "ultra": (24, 0.025, 12000)}
_worker = threading.Lock()


def profile(path, level, side):
    stat = path.stat()
    with _worker:
        return _read(path, stat.st_mtime_ns, stat.st_size, level, side)


@functools.lru_cache(maxsize=2048)
def _read(path, modified, size, level, side):
    seconds, step, rate = LEVELS[level]
    seek = ["-sseof", str(-seconds)] if side == "outro" else []
    try:
        proc = util.run(["ffmpeg", "-v", "error", *seek, "-i", path, "-t", seconds,
                         "-vn", "-ac", 1, "-ar", rate, "-f", "s16le", "-"], timeout=12)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    samples = array.array("h")
    samples.frombytes(proc.stdout)
    if sys.byteorder != "little":
        samples.byteswap()
    width = round(rate * step)
    envelope = [math.sqrt(sum(v * v for v in samples[i:i + width]) / width)
                for i in range(0, len(samples) - width + 1, width)]
    if not envelope or proc.returncode:
        return {}
    boundary = envelope[:round(2 / step)] if side == "intro" else envelope[-round(2 / step):]
    typical = max(100, sorted(envelope)[int(len(envelope) * .85)])
    strength = min(1, sum(boundary) / len(boundary) / typical)
    beat = 0
    if level in ("best", "ultra"):
        attacks = [max(0, b - a) for a, b in zip(envelope, envelope[1:])]
        scores = []
        for lag in range(round(.33 / step), round(.86 / step) + 1):
            left, right = attacks[:-lag], attacks[lag:]
            norm = math.sqrt(sum(x*x for x in left) * sum(x*x for x in right))
            if norm:
                scores.append((sum(a*b for a, b in zip(left, right)) / norm, lag))
        if scores and max(scores)[0] > .60:
            beat = max(scores)[1] * step
    return {"strength": round(strength, 3), "beat": beat}
