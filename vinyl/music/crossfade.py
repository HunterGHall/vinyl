"""Small, CPU-only profiles of the two ends of a local track, saved in the database once worked out."""
import array
import math
import subprocess
import sys
import threading

from ..base import db, util
from . import aisync

# Window length, envelope resolution, and PCM sample rate.
LEVELS = {"fast": (6, 0.20, 4000), "better": (10, 0.10, 6000),
          "best": (16, 0.05, 8000), "ultra": (24, 0.025, 12000)}
VERSION = 1  # raise when the analysis changes, so saved results are worked out again
_worker = threading.Lock()


def _saved(path, stat, level, side):
    row = db.connection().execute(
        "SELECT strength, beat FROM crossfade WHERE track_id = ? AND level = ? AND side = ?"
        " AND mtime = ? AND size = ? AND version = ?",
        (path.name, level, side, stat.st_mtime_ns, stat.st_size, VERSION)).fetchone()
    return {"strength": row["strength"], "beat": row["beat"]} if row else None


def profile(path, level, side):
    """{strength, beat}, or {} when it can't be had right now (the player then uses the plain overlap)."""
    stat = path.stat()
    saved = _saved(path, stat, level, side)
    if saved:
        return saved
    if aisync.busy():
        return {}
    with _worker:
        result = _saved(path, stat, level, side) or _read(path, level, side)
        if result:
            conn = db.connection()
            with conn:
                conn.execute("INSERT OR REPLACE INTO crossfade VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                             (path.name, level, side, stat.st_mtime_ns, stat.st_size, VERSION,
                              result["strength"], result["beat"]))
        return result


def _read(path, level, side):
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
