"""Adding songs from files on this computer: the page streams each file here, and it is tidied
into the library like a downloaded song: named "Artist - Title", with its cover art (taken from
the file's own tags when it has one) and album name."""

import json
import re
import shutil
import uuid
from pathlib import Path

from .. import library
from ..base import store, util
from ..base.store import paths

MAX_BYTES = 1_500_000_000  # per file
CHUNK = 1 << 20


class ImportFailed(Exception):
    pass


def _read_tags(path: Path):
    """(title, artist, album) from the file's own tags, empty strings when absent."""
    try:
        out = util.run(["ffprobe", "-v", "quiet", "-print_format", "json", "-show_entries", "format_tags", path])
        tags = json.loads(out.stdout or b"{}")["format"]["tags"]
    except (OSError, ValueError, KeyError, TypeError):
        return "", "", ""
    lower = {k.lower(): str(v).strip() for k, v in tags.items()}
    return lower.get("title", ""), lower.get("artist") or lower.get("album_artist", ""), lower.get("album", "")


def _extract_cover(audio: Path, cover: Path) -> None:
    """Saves the picture embedded in the file (if any) as a 300 px square cover."""
    paths().covers.mkdir(parents=True, exist_ok=True)
    try:
        ok = util.run([
            "ffmpeg", "-y", "-v", "quiet", "-i", audio, "-an", "-frames:v", "1",
            "-vf", "scale=300:300:force_original_aspect_ratio=increase,crop=300:300", cover,
        ]).returncode == 0
    except OSError:
        ok = False
    if not ok:
        cover.unlink(missing_ok=True)


def receive(name: str, chunks) -> dict:
    """Streams one uploaded song into the library. `name` is the file's name on the user's
    computer; `chunks` yields its bytes."""
    from ..music import lyrics

    # only the file's own name, whatever folders the browser mentioned
    base = re.split(r"[/\\]", name)[-1].strip()
    ext = Path(base).suffix[1:].lower()
    if ext not in library.AUDIO_EXTS:
        raise ImportFailed(f"{base} isn't a supported audio file ({', '.join(library.AUDIO_EXTS)}).")
    stem = Path(base).stem

    # 1. write it to a scratch folder inside the library (not scanned as songs)
    incoming = paths().library / ".incoming"
    incoming.mkdir(parents=True, exist_ok=True)
    tmp = incoming / f"{uuid.uuid4().hex[:12]}.{ext}"
    try:
        copied = 0
        with open(tmp, "wb") as f:
            for chunk in chunks:
                copied += len(chunk)
                if copied > MAX_BYTES:
                    raise ImportFailed("That file is too large.")
                f.write(chunk)
        if copied == 0:
            raise ImportFailed("That file is empty.")

        # 2. name it "Artist - Title" from its tags; a file already called that way keeps its name
        tag_title, tag_artist, album = _read_tags(tmp)
        artist_part, sep, title_part = stem.partition(" - ")
        if sep and not tag_title:
            artist, title = artist_part.strip(), title_part.strip()
        else:
            artist, title = tag_artist, tag_title or stem.strip()
        display = f"{artist} - {title}" if artist else title
        final = paths().library / f"{util.sanitize_filename(display)[:150]}.{ext}"
        if final.exists():
            return {"id": final.name, "title": title, "artist": artist, "duplicate": True}
        try:
            tmp.rename(final)
        except OSError:
            shutil.copyfile(tmp, final)

        # 3. cover, album, and the usual follow-ups (lyrics, loudness, album lookup)
        _extract_cover(final, library.cover_path_for(final))
        library.remember_real_names(final, title, artist)
        library.remember_album(final, album)
        library.invalidate_library_cache()
        library.scan_loudness_async()
        library.backfill_albums_async()
        lyrics.prefetch_async([final.name])
        return {"id": final.name, "title": title, "artist": artist, "album": album, "duplicate": False}
    except (ImportFailed, OSError) as e:
        store.warn(f"Couldn't add {base}: {e}")
        raise ImportFailed(str(e)) from None
    finally:
        tmp.unlink(missing_ok=True)
