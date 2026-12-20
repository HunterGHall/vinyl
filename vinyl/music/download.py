"""Downloading: YouTube/Spotify links -> mp3 files in the library, via the yt-dlp and ffmpeg
command-line tools, tracked as background jobs."""

import copy
import json
import re
import subprocess
import threading
import time
from pathlib import Path

from .. import library
from ..base import store, util
from ..base.store import paths
from ..system import deps
from . import lyrics, spotify


class DownloadFailed(Exception):
    pass


# ---------------- jobs ----------------


class Job:
    """A background job's state, shared between its worker thread and the status route."""

    def __init__(self, state: dict):
        self.state = state
        self.lock = threading.Lock()

    def set(self, **values):
        with self.lock:
            self.state.update(values)

    def push(self, key: str, item):
        with self.lock:
            self.state[key].append(item)

    def snapshot(self) -> dict:
        with self.lock:
            return copy.deepcopy(self.state)


_jobs: dict = {}
_jobs_lock = threading.Lock()


def register(job: Job) -> str:
    job_id = library.new_id()
    with _jobs_lock:
        _jobs[job_id] = job
    return job_id


def lookup(job_id: str):
    with _jobs_lock:
        return _jobs.get(job_id)


def _new_download_job(kind: str) -> Job:
    return Job({
        "kind": kind,  # "track" | "playlist"
        "status": "downloading",  # downloading | done | error
        "percent": "",  # label for the file being fetched: "42.0%" / "Converting..." / ...
        "fraction": 0.0,  # 0..1 progress of the file being fetched
        "current_title": None,
        "title": None,  # final title, for a "track" job
        "as_playlist": True,  # False when a playlist link was imported as plain songs
        "playlist_id": None,
        "playlist_name": None,
        "total": 0,
        "duplicate": False,  # a "track" job whose track was already in the library
        "skipped": [],  # [{id, title}] already in library (playlist job)
        "added": [],
        "failed": [],  # [{title, error}]
        "error": None,
    })


# ---------------- yt-dlp ----------------


def _num(s: str) -> float:
    try:
        return float(s.strip())
    except ValueError:
        return 0.0


def _apply_progress(job: Job, status: str, downloaded: float, total: float, title: str) -> None:
    if status == "downloading":
        if total > 0:
            f = max(0.0, min(downloaded / total, 1.0))
            job.set(fraction=f, percent=f"{f * 100:.1f}%")
        else:
            job.set(percent="")  # size unknown: the page shows an indeterminate bar
        if title and title != "NA":
            job.set(current_title=title)
    elif status == "finished":
        job.set(fraction=1.0, percent="Converting...")


def _run_ytdlp(target: str, job: Job | None) -> dict:
    # A fresh extraction can recover an expired media URL. Retry only the
    # transfer, before any library writes or playlist updates.
    try:
        return _run_ytdlp_once(target, job)
    except DownloadFailed as exc:
        if "unable to download video data: HTTP Error 403" not in str(exc):
            raise
    if job:
        job.set(fraction=0.0, percent="Retrying download...")
    time.sleep(1)
    return _run_ytdlp_once(target, job)


def _run_ytdlp_once(target: str, job: Job | None) -> dict:
    """Runs yt-dlp on `target` (a URL or `ytsearch1:...`), downloading one video as mp3 into the
    library. Returns its info dict."""
    template = paths().library / "%(title)s.%(ext)s"
    args = ["yt-dlp", "--no-warnings", "--newline", "--progress", "--no-simulate", "--no-playlist",
            "-f", "bestaudio/best", "-x", "--audio-format", "mp3", "--audio-quality", "192", "-o", template]
    ffmpeg = deps.find("ffmpeg")
    if ffmpeg:
        args += ["--ffmpeg-location", ffmpeg.parent]
    args += [
        "--progress-template",
        "download:PROG\t%(progress.status)s\t%(progress.downloaded_bytes)s\t%(progress.total_bytes)s\t%(progress.total_bytes_estimate)s\t%(info.title)s",
        "--print", "after_move:JSON:%()j", target,
    ]
    try:
        child = util.popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", errors="replace")
    except OSError as e:
        raise DownloadFailed(deps.friendly(f"Couldn't run yt-dlp ({e})")) from None

    errors: list = []
    drain = threading.Thread(target=lambda: errors.extend(line.rstrip("\n") for line in child.stderr), daemon=True)
    drain.start()

    info = None
    for line in child.stdout:
        line = line.rstrip("\n")
        if line.startswith("JSON:"):
            try:
                info = json.loads(line[5:])
            except ValueError:
                pass
        elif line.startswith("PROG\t") and job:
            f = line[5:].split("\t", 4)
            if len(f) == 5:
                downloaded, total, estimate = _num(f[1]), _num(f[2]), _num(f[3])
                _apply_progress(job, f[0], downloaded, total if total > 0 else estimate, f[4])
    code = child.wait()
    drain.join(timeout=5)
    if info is not None and code == 0:
        return info
    message = next((e.removeprefix("ERROR: ") for e in reversed(errors) if "ERROR" in e), errors[-1] if errors else None)
    raise DownloadFailed(deps.friendly(message) if message else f"yt-dlp failed (exit code {code})")


def _final_path(info: dict) -> Path:
    requested = info.get("requested_downloads") or []
    path = (requested[-1].get("filepath") if requested else None) or info.get("filepath")
    if not path:
        raise DownloadFailed("yt-dlp didn't report where the file went")
    return Path(path)


def youtube_track_fields(info: dict):
    """Best-effort (title, artist). Prefers YouTube's "Music in this video" metadata, which is
    far more reliable than the raw video title, then the uploading channel's name."""

    def first(*keys):
        return next((v.strip() for v in (info.get(k) for k in keys) if isinstance(v, str) and v.strip()), "")

    title = first("track", "title")
    artist = first("artist", "creator", "channel", "uploader")
    if artist:
        head, sep, rest = title.partition(" - ")
        if sep and head.strip().lower() == artist.lower():
            title = rest.strip()
    return title, artist


def _same_file(a: Path, b: Path) -> bool:
    try:
        return a.samefile(b)
    except OSError:
        return False


def _rename_with_artist(path: Path, title: str, artist: str):
    """Renames a download to "Artist - Title", moving its cover along. Returns (path, name)."""
    if not artist or title.lower().startswith(artist.lower()) or not path.is_file():
        return path, title
    display = f"{artist} - {title}"
    final = path.with_name(f"{util.sanitize_filename(display)}{path.suffix}")
    if not _same_file(final, path):
        try:
            final.unlink(missing_ok=True)
            path.rename(final)
        except OSError:
            return path, title
        old_cover = library.cover_path_for(path)
        if old_cover.is_file():
            new_cover = library.cover_path_for(final)
            new_cover.unlink(missing_ok=True)
            old_cover.rename(new_cover)
    return final, display


def _download_youtube(url: str, job: Job | None):
    """Downloads a single video, ignoring any playlist it's part of. Returns (path, title)."""
    info = _run_ytdlp(url, job)
    path = _final_path(info)
    title, artist = youtube_track_fields(info)
    title = title or path.stem
    final, display = _rename_with_artist(path, title, artist)
    library.remember_real_names(final, title, artist)
    if isinstance(info.get("thumbnail"), str):
        util.download_image(info["thumbnail"], library.cover_path_for(final))
    if isinstance(info.get("id"), str):
        library.record_source(f"yt:{info['id']}", final.name)
    library.invalidate_library_cache()
    return final, display


def _move_to(downloaded: Path, display: str) -> Path:
    final = paths().library / f"{util.sanitize_filename(display)}.mp3"
    if not _same_file(final, downloaded):
        final.unlink(missing_ok=True)
        downloaded.rename(final)
    return final


def _download_spotify(url: str, job: Job | None):
    """A Spotify track link, via its best match on YouTube. Returns (path, name, duplicate)."""
    key = library.source_key(url)
    existing = library.existing_for_source(key)
    if existing:
        return existing, existing.stem, True
    title, artist, cover = spotify.fetch_track_metadata(url)
    if not title:
        raise DownloadFailed("Could not read that Spotify link - check it's a track URL.")
    display = f"{artist} - {title}" if artist else title
    expected = paths().library / f"{util.sanitize_filename(display)}.mp3"
    if expected.is_file():
        if key:
            library.record_source(key, expected.name)
        return expected, expected.stem, True

    query = f"{artist} {title} audio" if artist else f"{title} audio"
    try:
        info = _run_ytdlp(f"ytsearch1:{query}", job)
    except DownloadFailed as e:
        if "yt-dlp failed" in str(e):
            raise DownloadFailed(f'No YouTube match found for "{query}"') from None
        raise
    final = _move_to(_final_path(info), display)
    library.remember_real_names(final, title, artist)
    if cover:
        util.download_image(cover, library.cover_path_for(final))
    if key:
        library.record_source(key, final.name)
    library.invalidate_library_cache()
    return final, display, False


def _list_youtube_playlist(url: str):
    """(playlist title, [(video id, title)]) from a quick listing that downloads nothing."""
    try:
        out = util.run(["yt-dlp", "--flat-playlist", "--ignore-errors", "--no-warnings", "--print",
                        "%(id)s\t%(playlist_title)s\t%(title)s", url])
    except OSError:
        return None, []
    title, entries = None, []
    for line in out.stdout.decode("utf-8", "replace").splitlines():
        ident, playlist, entry = (line.split("\t", 2) + ["", ""])[:3]
        if not ident or ident == "NA":
            continue
        if title is None and playlist and playlist != "NA":
            title = playlist
        entries.append((ident, entry))
    return title, entries


def search_youtube(query: str) -> list:
    """YouTube songs matching `query` (nothing is downloaded)."""
    try:
        out = util.run(["yt-dlp", "--flat-playlist", "--no-warnings", "--ignore-errors", "--print",
                        "%(id)s\t%(duration)s\t%(channel,uploader)s\t%(title)s", f"ytsearch12:{query}"])
    except OSError as e:
        raise DownloadFailed(f"Couldn't run yt-dlp ({e}) - is it installed and on PATH?") from None
    results = []
    for line in out.stdout.decode("utf-8", "replace").splitlines():
        ident, seconds, channel, title = (line.split("\t", 3) + ["", "", ""])[:4]
        duration = _num(seconds)
        # skip live streams / unknown lengths and hour-long mixes
        if len(ident) != 11 or duration <= 0 or duration > 1500 or not title:
            continue
        artist = re.sub(r"(?: - Topic)+$", "", channel)
        results.append({
            "id": ident,
            "url": f"https://www.youtube.com/watch?v={ident}",
            "title": title,
            "artist": "" if artist == "NA" else artist,
            "duration": duration,
            "thumbnail": f"https://i.ytimg.com/vi/{ident}/mqdefault.jpg",
            "in_library": library.existing_for_source(f"yt:{ident}") is not None,
        })
    if not results and out.returncode != 0:
        raise DownloadFailed("Couldn't search right now. Check your connection and try again.")
    return results


def search_catalog(query: str) -> list:
    """Songs from Apple's public music catalog, for clean artist/title/album art; the audio
    itself is matched on YouTube when a song is downloaded."""
    url = f"https://itunes.apple.com/search?media=music&entity=song&limit=50&term={util.quote_all(query)}"
    try:
        found = json.loads(util.http_get_text(url, 15, 2)).get("results") or []
    except util.HttpError:
        raise DownloadFailed("Couldn't reach the music catalog. Check your connection and try again.") from None
    except ValueError as e:
        raise DownloadFailed(str(e)) from None
    results, seen = [], set()
    for r in found:
        ident, title = r.get("trackId"), r.get("trackName")
        if not isinstance(ident, int) or not isinstance(title, str):
            continue
        artist = r.get("artistName") or ""
        # the same song often comes back once per album, single and compilation: keep the first
        same = "".join(c for c in f"{artist}\x01{title}".lower() if c.isalnum() or c == "\x01")
        if same in seen:
            continue
        seen.add(same)
        if len(results) >= 30:
            break
        duration = (r.get("trackTimeMillis") or 0) / 1000
        art = r.get("artworkUrl100") or ""
        key = f"apple:{ident}"
        results.append({
            "kind": "catalog",
            "id": key,
            "title": title,
            "artist": artist,
            "album": r.get("collectionName"),
            "duration": duration,
            "thumbnail": art.replace("100x100bb", "200x200bb"),
            "in_library": _catalog_existing(key, artist, title) is not None,
            "catalog": {"id": key, "title": title, "artist": artist, "album": r.get("collectionName"),
                        "duration": duration, "cover": art.replace("100x100bb", "600x600bb")},
        })
    return results


def _catalog_display(title: str, artist: str) -> str:
    return f"{artist} - {title}" if artist else title


def _catalog_existing(key: str, artist: str, title: str):
    existing = library.existing_for_source(key)
    if existing:
        return existing
    path = paths().library / f"{util.sanitize_filename(_catalog_display(title, artist))}.mp3"
    return path if path.is_file() else None


def catalog_in_library(key: str, artist: str, title: str) -> bool:
    return _catalog_existing(key, artist, title) is not None


def _download_catalog(item: dict, job: Job):
    """A catalog song, via the YouTube result whose length is closest. Returns (path, name, dup)."""

    def text(k):
        v = item.get(k)
        return v if isinstance(v, str) else ""

    key, title, artist = text("id"), text("title").strip(), text("artist").strip()
    if not key or not title:
        raise DownloadFailed("That song is missing its details.")
    existing = _catalog_existing(key, artist, title)
    if existing:
        library.record_source(key, existing.name)
        return existing, existing.stem, True

    query = f"{artist} {title} audio" if artist else f"{title} audio"
    target = item.get("duration") if isinstance(item.get("duration"), (int, float)) else 0
    try:
        matches = search_youtube(query)
    except DownloadFailed:
        matches = []
    close = [m for m in matches if target <= 0 or abs(m["duration"] - target) <= 12]
    best = min(close, key=lambda m: abs(m["duration"] - target)) if close else (matches[0] if matches else None)

    info = _run_ytdlp(best["url"] if best else f"ytsearch1:{query}", job)
    display = _catalog_display(title, artist)
    final = _move_to(_final_path(info), display)
    library.remember_real_names(final, title, artist)
    if text("album").strip():
        library.remember_album(final, text("album"))
    if text("cover"):
        util.download_image(text("cover"), library.cover_path_for(final))
    library.record_source(key, final.name)
    if isinstance(info.get("id"), str):
        library.record_source(f"yt:{info['id']}", final.name)
    library.invalidate_library_cache()
    return final, display, False


def _after_import(new_ids: list) -> None:
    library.scan_loudness_async()  # measure whatever was just added
    library.backfill_albums_async()
    lyrics.prefetch_async(new_ids)  # retries any lookups that failed while offline


def _prepare() -> None:
    paths().library.mkdir(parents=True, exist_ok=True)
    paths().covers.mkdir(parents=True, exist_ok=True)


def start_catalog(item: dict) -> str:
    job = _new_download_job("track")
    job_id = register(job)

    def work():
        new_ids = []
        try:
            _prepare()
            path, title, duplicate = _download_catalog(item, job)
            job.set(duplicate=duplicate, title=title, id=path.name)
            if not duplicate:
                job.set(percent="Fetching lyrics...")
                lyrics.fetch_with_song(path)
                new_ids.append(path.name)
            job.set(status="done")
        except Exception as e:
            store.error(f"Catalog download failed for {item.get('title')}: {e}")
            job.set(status="error", error=str(e))
        _after_import(new_ids)

    threading.Thread(target=work, daemon=True).start()
    return job_id


# ---------------- import jobs ----------------


def _finish_track(job: Job, playlist_id, path: Path) -> None:
    if playlist_id:
        library.add_track_to_playlist_record(playlist_id, path.name)
    job.set(percent="Fetching lyrics...")
    lyrics.fetch_with_song(path)
    job.set(fraction=0.0, percent="")


def _run_playlist_import(url: str, job: Job, as_playlist: bool) -> None:
    """Downloads every track of a playlist link, optionally collecting them into a playlist."""
    job.set(as_playlist=as_playlist)

    if util.is_spotify_playlist_url(url):
        title, track_urls = spotify.fetch_playlist_tracks(url)
        if not track_urls:
            raise DownloadFailed("Could not read tracks from that Spotify playlist link.")
        playlist = library.create_playlist_record(title or "Imported Playlist") if as_playlist else None
        pid = playlist["id"] if playlist else None
        job.set(playlist_id=pid, total=len(track_urls),
                playlist_name=(title or "Imported Playlist") if as_playlist else (title or "Spotify playlist"))
        for track_url in track_urls:
            job.set(current_title=None)
            try:
                path, track_title, duplicate = _download_spotify(track_url, job)
            except Exception as e:
                store.warn(f"Download failed for {track_url}: {e}")
                job.push("failed", {"title": track_url, "error": str(e)})
                continue
            job.set(current_title=track_title)
            if duplicate:
                if pid:
                    library.add_track_to_playlist_record(pid, path.name)
                job.set(fraction=0.0, percent="")
            else:
                _finish_track(job, pid, path)
            job.push("skipped" if duplicate else "added", {"id": path.name, "title": track_title})
        return

    playlist = library.create_playlist_record("Importing playlist...") if as_playlist else None
    pid = playlist["id"] if playlist else None
    job.set(playlist_id=pid, playlist_name="Importing playlist..." if as_playlist else "YouTube playlist")
    playlist_title, entries = _list_youtube_playlist(url)
    job.set(total=len(entries))
    for ident, entry_title in entries:
        existing = library.existing_for_source(f"yt:{ident}")
        if existing:
            # already downloaded: still belongs in the playlist, just don't re-fetch it
            if pid:
                library.add_track_to_playlist_record(pid, existing.name)
            job.push("skipped", {"id": existing.name, "title": existing.stem})
            continue
        job.set(current_title=entry_title, fraction=0.0)
        try:
            path, title = _download_youtube(f"https://www.youtube.com/watch?v={ident}", job)
        except Exception as e:
            store.warn(f"Download failed for {ident}: {e}")
            job.push("failed", {"title": entry_title, "error": str(e)})
            continue
        _finish_track(job, pid, path)
        job.push("added", {"id": path.name, "title": title})
    final_name = playlist_title or "Imported Playlist"
    if pid:
        library.rename_playlist_record(pid, final_name)
    job.set(playlist_name=final_name)
    state = job.snapshot()
    if not state["added"] and not state["skipped"]:
        raise DownloadFailed("Could not read any tracks from that YouTube playlist link.")


def _run_single(url: str, job: Job):
    """Returns the new track id, or None for a duplicate."""
    if util.is_spotify_url(url):
        path, title, duplicate = _download_spotify(url, job)
    else:
        existing = library.existing_for_source(library.source_key(url))
        if existing:
            path, title, duplicate = existing, existing.stem, True
        else:
            (path, title), duplicate = _download_youtube(url, job), False
    job.set(duplicate=duplicate, title=title, id=path.name)
    if duplicate:
        return None
    job.set(percent="Fetching lyrics...")
    lyrics.fetch_with_song(path)
    return path.name


def start(url: str, mode: str, as_playlist: bool) -> str:
    job = _new_download_job("playlist" if mode == "playlist" else "track")
    job_id = register(job)

    def work():
        new_ids = []
        try:
            _prepare()
            if mode == "playlist":
                _run_playlist_import(url, job, as_playlist)
            else:
                added = _run_single(url, job)
                new_ids = [added] if added else []
            job.set(status="done")
        except Exception as e:
            store.error(f"Download job failed for {url}: {e}")
            job.set(status="error", error=str(e))
        if mode == "playlist":
            new_ids = [i["id"] for i in job.snapshot()["added"]]
        _after_import(new_ids)

    threading.Thread(target=work, daemon=True).start()
    return job_id
