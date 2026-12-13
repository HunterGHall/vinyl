"""Reading Spotify links without credentials: oEmbed plus the public embed page."""

import json
import re

from ..base import store, util

NEXT_DATA_RE = re.compile(r'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
TRACK_ID_RE = re.compile(r"open\.spotify\.com/(?:intl-[a-z]+/)?track/([A-Za-z0-9]+)")
PLAYLIST_ID_RE = re.compile(r"open\.spotify\.com/(?:intl-[a-z]+/)?playlist/([A-Za-z0-9]+)")
ARTIST_RE = re.compile(r'"artists":\[\{"name":"([^"]+)"')
TRACK_URI_RE = re.compile(r'"uri":"spotify:track:([A-Za-z0-9]+)"')


def _oembed(url: str) -> dict:
    text = util.http_get_text(f"https://open.spotify.com/oembed?url={util.quote_all(url)}", 15, 3)
    return json.loads(text)


def _embed_data(kind: str, ident: str):
    """(raw html, parsed page data or None) of a Spotify embed page. Reading the JSON in its
    script tag is sturdier than pattern-matching markup, with the patterns as the fallback."""
    html = util.http_get_text(f"https://open.spotify.com/embed/{kind}/{ident}", 15, 3)
    data = None
    m = NEXT_DATA_RE.search(html)
    if m:
        try:
            data = json.loads(m.group(1))
        except ValueError:
            store.warn("Spotify embed page had unreadable JSON")
    return html, data


def _objects(node):
    """Every object nested anywhere in `node`, in document order."""
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _objects(value)
    elif isinstance(node, list):
        for value in node:
            yield from _objects(value)


def _artist_from(page):
    for d in _objects(page):
        artists = d.get("artists")
        if isinstance(artists, list) and artists and isinstance(artists[0], dict) and artists[0].get("name"):
            return artists[0]["name"]
        subtitle = d.get("subtitle")
        if isinstance(subtitle, str) and str(d.get("uri", "")).startswith("spotify:track:"):
            return subtitle
    return ""


def fetch_track_metadata(url: str):
    """(title, artist, cover_url or None) for a Spotify track link."""
    data = _oembed(url)
    title = data.get("title") or ""
    cover = data.get("thumbnail_url")
    artist = ""
    m = TRACK_ID_RE.search(url)
    if m:
        try:
            html, page = _embed_data("track", m.group(1))
            artist = _artist_from(page)
            if not artist:
                found = ARTIST_RE.search(html)
                artist = found.group(1) if found else ""
            if not artist:
                store.warn("Spotify track page had no artist - its layout may have changed")
        except util.HttpError as e:
            store.warn(f"Couldn't read the artist for {url}: {e}")
    return title, artist, cover


def fetch_playlist_tracks(url: str):
    """(playlist_title, [track_url, ...]). The embed page only lists the first ~100 tracks."""
    title = _oembed(url).get("title") or ""
    track_urls = []
    m = PLAYLIST_ID_RE.search(url)
    if m:
        html, page = _embed_data("playlist", m.group(1))
        ids = [
            d["uri"][len("spotify:track:"):]
            for d in _objects(page)
            if isinstance(d.get("uri"), str) and d["uri"].startswith("spotify:track:")
        ]
        if not ids:
            ids = TRACK_URI_RE.findall(html)
        if not ids:
            store.warn("Spotify playlist page had no tracks - its layout may have changed")
        track_urls = [f"https://open.spotify.com/track/{i}" for i in dict.fromkeys(ids)]
    return title, track_urls
