"""Vinyl's own entry in the Windows media overlay (the volume flyout and lock screen), named "Vinyl".

The web view would otherwise publish the media session itself, under its own process (msedgewebview2.exe), and Windows
shows that as "Unknown app". Here Vinyl's own process publishes it instead: the process already has the app id that the
installer's shortcuts carry (see desktop.APP_ID), so the overlay uses the name and icon of those shortcuts.

The page tells us what is playing (POST /api/media/state); presses of the overlay's buttons join the media-key queue
(mediakeys), which the page already acts on. If the Windows media libraries are missing, `start()` returns False and the
web view's own session is left alone."""

import asyncio
import sys
import threading
import urllib.request
from datetime import timedelta

from . import mediakeys

_lock = threading.Lock()
_s = None  # the SystemMediaTransportControls, once started
_mod: dict = {}
_cover = ""


def enabled() -> bool:
    return _s is not None


def start() -> bool:
    global _s
    if sys.platform != "win32" or _s is not None:
        return _s is not None
    try:
        from winrt.windows.foundation import Uri
        from winrt.windows.media import (
            MediaPlaybackStatus, MediaPlaybackType, SystemMediaTransportControlsButton as Btn,
            SystemMediaTransportControlsTimelineProperties as Timeline,
        )
        from winrt.windows.media.playback import MediaPlayer
        from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream, RandomAccessStreamReference

        player = MediaPlayer()
        player.command_manager.is_enabled = False  # we report state ourselves; the player has nothing to play
        s = player.system_media_transport_controls
        s.is_enabled = True
        s.is_play_enabled = s.is_pause_enabled = s.is_next_enabled = s.is_previous_enabled = s.is_stop_enabled = True
        keys = {Btn.PLAY: "play_pause", Btn.PAUSE: "play_pause", Btn.NEXT: "next", Btn.PREVIOUS: "prev", Btn.STOP: "stop"}

        def pressed(_sender, args):
            key = keys.get(args.button)
            if key:
                mediakeys.push(key)

        s.add_button_pressed(pressed)
        _mod.update(player=player, Uri=Uri, Status=MediaPlaybackStatus, Type=MediaPlaybackType, Timeline=Timeline,
                    Stream=RandomAccessStreamReference, Memory=InMemoryRandomAccessStream, Writer=DataWriter)
        _s = s
        mediakeys.enable()  # the page polls for presses
        return True
    except Exception:  # not installed, or Windows refused: leave the web view's own session alone
        return False


def update(title: str, artist: str, album: str, cover: str, playing: bool, position: float, duration: float) -> None:
    """Shows the current song and play state in the overlay."""
    global _cover
    if _s is None:
        return
    with _lock:
        try:
            u = _s.display_updater
            u.type = _mod["Type"].MUSIC
            u.music_properties.title = title or ""
            u.music_properties.artist = artist or ""
            u.music_properties.album_title = album or ""
            if cover != _cover:
                _cover = cover
                u.thumbnail = None
                if cover.startswith(("http://127.0.0.1", "http://localhost")):
                    threading.Thread(target=_set_cover, args=(cover,), daemon=True).start()
            u.update()
            _s.playback_status = _mod["Status"].PLAYING if playing else _mod["Status"].PAUSED
            if duration > 0:
                t = _mod["Timeline"]()
                t.start_time = timedelta(0)
                t.min_seek_time = timedelta(0)
                t.end_time = t.max_seek_time = timedelta(seconds=duration)
                t.position = timedelta(seconds=max(0.0, min(position, duration)))
                _s.update_timeline_properties(t)
        except Exception:
            pass  # a hiccup in the overlay must never affect playback


def _set_cover(url: str) -> None:
    """Fetches the cover from Vinyl's own server and gives it to the overlay (the overlay can't fetch a local address itself)."""
    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            data = r.read(8_000_000)

        async def build():
            stream = _mod["Memory"]()
            writer = _mod["Writer"](stream)
            writer.write_bytes(data)
            await writer.store_async()
            await writer.flush_async()
            writer.detach_stream()
            stream.seek(0)
            return _mod["Stream"].create_from_stream(stream)

        ref = asyncio.run(build())
        with _lock:
            if url == _cover and _s is not None:  # still the current song
                _s.display_updater.thumbnail = ref
                _s.display_updater.update()
    except Exception:
        pass


def clear() -> None:
    if _s is None:
        return
    with _lock:
        try:
            _s.display_updater.clear_all()
            _s.playback_status = _mod["Status"].CLOSED
        except Exception:
            pass
