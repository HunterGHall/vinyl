"""Library tools: duplicate finding/merging and name fixing."""

import hashlib
import json
import re
import threading
from pathlib import Path

from .. import library
from ..base import store, util
from ..base.store import lock, paths, save

# ---------------- finding duplicates ----------------
# Two kinds: byte-identical files (whatever they're called), and the same song saved twice -
# same title (ignoring "(feat. ...)"-style suffixes), same lead artist, nearly the same length.

# A file's hash only changes if the file does, so scans after the first reuse it.
_hash_cache: dict = {}
_hash_lock = threading.Lock()


def _cached_sha1(path: Path) -> str:
    stat = path.stat()
    stamp = (stat.st_size, stat.st_mtime_ns)
    with _hash_lock:
        hit = _hash_cache.get(path)
    if hit and hit[0] == stamp:
        return hit[1]
    digest = hashlib.sha1()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            digest.update(chunk)
    with _hash_lock:
        _hash_cache[path] = (stamp, digest.hexdigest())
    return digest.hexdigest()


def find_duplicate_groups() -> list:
    from ..music import lyrics

    meta, stats, playlists = library.load_meta(), library.load_stats(), library.load_playlists()
    tracks = library.find_track_paths()
    library.warm_durations(tracks)
    items = []
    for path in tracks:
        title, artist = library.name_fields(path, meta)
        items.append({
            "name": path.name,
            "path": path,
            "title": title,
            "artist": artist,
            "duration": library.track_duration(path),
            "size": path.stat().st_size if path.exists() else 0,
            "title_key": util.words(lyrics.clean_title(title)),
            "artist_key": util.words(lyrics.first_artist(artist)),
        })
    parent = list(range(len(items)))

    def root(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        parent[root(a)] = root(b)

    # 1) identical bytes - only hash files that share a size
    hashes, by_size = {}, {}
    for i, item in enumerate(items):
        by_size.setdefault(item["size"], []).append(i)
    for same_size in (v for v in by_size.values() if len(v) > 1):
        by_hash = {}
        for i in same_size:
            try:
                hashes[i] = _cached_sha1(items[i]["path"])
            except OSError:
                continue
            by_hash.setdefault(hashes[i], []).append(i)
        for same in by_hash.values():
            for other in same[1:]:
                union(same[0], other)

    # 2) the same song under a different name
    by_title = {}
    for i, item in enumerate(items):
        if item["title_key"]:
            by_title.setdefault(item["title_key"], []).append(i)
    for group in by_title.values():
        for n, a in enumerate(group):
            for b in group[n + 1:]:
                x, y = items[a], items[b]
                if x["duration"] == 0 or y["duration"] == 0 or abs(x["duration"] - y["duration"]) > 3:
                    continue
                if x["artist_key"] and y["artist_key"] and x["artist_key"] != y["artist_key"]:
                    continue
                union(a, b)

    groups = {}
    for i in range(len(items)):
        groups.setdefault(root(i), []).append(i)
    playlist_count = {}
    for playlist in playlists:
        for t in library.track_ids_of(playlist):
            playlist_count[t] = playlist_count.get(t, 0) + 1

    result = []
    for group in (g for g in groups.values() if len(g) > 1):
        # keep the most-played, then most-playlisted, then biggest, then the fuller name
        group.sort(key=lambda i: (
            -library.plays_of(stats, items[i]["name"]),
            -playlist_count.get(items[i]["name"], 0),
            -items[i]["size"],
            -len(items[i]["name"]),
        ))
        identical = all(i in hashes for i in group) and len({hashes[i] for i in group}) == 1
        files = [
            {
                "id": items[i]["name"], "title": items[i]["title"], "artist": items[i]["artist"],
                "duration": items[i]["duration"], "size": items[i]["size"],
                "plays": library.plays_of(stats, items[i]["name"]),
                "playlists": playlist_count.get(items[i]["name"], 0),
                "cover": library.cover_url(items[i]["path"]),
                "keep": n == 0,
            }
            for n, i in enumerate(group)
        ]
        result.append({"reason": "identical" if identical else "same-song", "files": files})
    result.sort(key=lambda g: g["files"][0]["title"].lower())
    for i, group in enumerate(result):
        group["id"] = i
    return result


def merge_duplicates(groups: list):
    """`[{keep, remove: [ids]}]` - deletes the `remove` copies, moving their play counts,
    playlist spots and import sources onto `keep`. Returns (removed, deleted)."""
    removed = []

    def exists(track_id):
        path = library.safe_track_path(track_id)
        return path is not None and path.is_file()

    with lock():
        playlists, stats, sources = library.load_playlists(), library.load_stats(), library.load_sources()
        merged_plays = {}
        for group in (g for g in groups if isinstance(g, dict)):
            keep = group.get("keep")
            if not isinstance(keep, str) or not exists(keep):
                continue
            listed = group.get("remove") if isinstance(group.get("remove"), list) else []
            drop = [t for t in listed if isinstance(t, str) and t != keep and exists(t)]
            if not drop:
                continue
            gone = set(drop)
            for playlist in playlists:
                ids = library.track_ids_of(playlist)
                if gone.intersection(ids):
                    playlist["track_ids"] = list(dict.fromkeys(keep if t in gone else t for t in ids))
            total = library.plays_of(stats, keep) + sum(library.plays_of(stats, t) for t in drop)
            if total:
                merged_plays[keep] = total
            sources = {k: (keep if v in gone else v) for k, v in sources.items()}
            removed.extend(drop)
        library.save_playlists(playlists)
        for track_id, count in merged_plays.items():
            library.set_play_count(track_id, count)
        save(paths().sources, sources)
    deleted = library.delete_tracks(removed) if removed else 0
    return len(removed), deleted


# ---------------- fixing old names ----------------
# Songs saved before real titles were kept can show "AC_DC" instead of "AC/DC", or have no
# artist at all. A scan finds them and suggests corrections.

SPACED_UNDERSCORE = re.compile(r"\s_\s")


def _needs_attention(title: str, artist: str) -> bool:
    return not artist or any(c in title or c in artist for c in ("_", "⧸"))


def guess_clean(text: str) -> str:
    """Best guess at undoing sanitizing: "A _ B" -> "A / B", "AC_DC" -> "AC/DC"."""
    s = SPACED_UNDERSCORE.sub(" / ", text.replace("⧸", "/"))
    return "".join(
        "/" if c == "_" and 0 < i < len(s) - 1 and s[i - 1].isalnum() and s[i + 1].isalnum() else c
        for i, c in enumerate(s)
    )


def _real_names_from_source(key: str):
    from ..music import download, spotify

    kind, _, ident = key.partition(":")
    if kind == "spotify":
        title, artist, _cover = spotify.fetch_track_metadata(f"https://open.spotify.com/track/{ident}")
        return (title.strip(), artist.strip()) if title else None
    if kind == "yt":
        out = util.run(["yt-dlp", "--skip-download", "--no-playlist", "--no-warnings", "--dump-json", f"https://www.youtube.com/watch?v={ident}"])
        title, artist = download.youtube_track_fields(json.loads(out.stdout))
        return (title, artist) if title else None
    return None


def _suggest_name(source_key, title: str, artist: str):
    """(title, artist, reason) for a better name, or None. A suggestion may only differ by
    punctuation (or fill in a missing artist)."""
    candidates = []
    if source_key:
        try:
            names = _real_names_from_source(source_key)
            if names:
                candidates.append((*names, "source"))
        except Exception as e:  # offline, gone, changed page: fall back to guessing
            store.warn(f"Couldn't read original names for {source_key}: {e}")
    candidates.append((guess_clean(title), guess_clean(artist), "guess"))
    for new_title, new_artist, reason in candidates:
        if (new_title, new_artist) == (title, artist) or util.words(new_title) != util.words(title):
            continue
        if artist and util.words(new_artist) != util.words(artist):
            continue
        return new_title, new_artist, reason
    return None


def _scan_names(job) -> None:
    with lock():
        by_file = {v: k for k, v in library.load_sources().items() if isinstance(v, str)}
    meta = library.load_meta()
    candidates = []
    for path in library.find_track_paths():
        entry = meta.get(path.name)
        if isinstance(entry, dict) and entry.get("auto") is not True:
            continue  # the user already edited this one
        title, artist = library.name_fields(path, meta)
        if _needs_attention(title, artist):
            candidates.append((path, title, artist))
    job.set(total=len(candidates))
    for path, title, artist in candidates:
        job.set(current=path.stem)
        suggestion = _suggest_name(by_file.get(path.name), title, artist)
        with job.lock:
            if suggestion:
                new_title, new_artist, reason = suggestion
                job.state["suggestions"].append({
                    "id": path.name,
                    "current": {"title": title, "artist": artist},
                    "suggested": {"title": new_title, "artist": new_artist},
                    "reason": reason,
                })
            else:
                job.state["unresolved"] += 1
            job.state["checked"] += 1
    job.set(status="done", current=None)


def start_name_scan() -> str:
    from ..music import download

    job = download.Job({
        "status": "running", "total": 0, "checked": 0, "current": None,
        "suggestions": [], "unresolved": 0, "error": None,
    })
    job_id = download.register(job)

    def work():
        try:
            _scan_names(job)
        except Exception as e:
            store.error(f"Name scan failed: {e}")
            job.set(status="error", error="Name scan failed", current=None)

    threading.Thread(target=work, daemon=True).start()
    return job_id
