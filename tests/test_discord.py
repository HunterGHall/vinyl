import json
import os
import struct
import sys
import threading
import time
import unittest
from unittest.mock import patch

from vinyl.music import discover

from vinyl.system import discord

SONG = {"title": "Take On Me", "artist": "a-ha", "album": "Hunting High & Low", "playing": True, "position": 30, "duration": 225}


class CoverTests(unittest.TestCase):
    url = "https://example.com/cover.jpg"

    def setUp(self):
        cache = patch.object(discord, "_covers", {})
        cache.start()
        self.addCleanup(cache.stop)

    @patch.object(discover, "_get")
    def test_missing_album_uses_track_and_artist(self, get):
        get.return_value = {"data": [
            {"title": "Song", "artist": {"name": "Other"}, "album": {"cover_big": "https://wrong"}},
            {"title": "Song", "artist": {"name": "Artist"}, "album": {"cover_medium": self.url}},
        ]}
        self.assertEqual(discord._cover("Artist", "", "Song"), self.url)
        self.assertEqual(discord._cover("Artist", "", "Song"), self.url)
        self.assertEqual(discord._cover("Artist", "", "Another song"), "")
        self.assertEqual(get.call_count, 3)  # the unmatched song also gets the plain search

    @patch.object(discover, "_get")
    def test_track_fallback_prefers_named_album(self, get):
        def track(album, url):
            return {"title": "Song", "artist": {"name": "Artist"}, "album": {"title": album, "cover_big": url}}
        get.side_effect = [{"data": []}, {"data": [track("Compilation", "https://other"), track("Album", self.url)]}]
        self.assertEqual(discord._cover("Artist feat. Guest", "Album", "Song"), self.url)

    @patch.object(discover, "_get")
    def test_catalog_failure_expires_and_recovers(self, get):
        get.side_effect = [discover.CatalogError("offline"), {"data": [
            {"title": "Album", "artist": {"name": "Artist"}, "cover_big": self.url}
        ]}]
        with patch.object(discord.time, "monotonic", return_value=100) as clock:
            self.assertEqual(discord._cover("Artist", "Album", "Song"), "")
            self.assertEqual(discord._cover("Artist", "Album", "Song"), "")
            clock.return_value += discord.RETRY
            self.assertEqual(discord._cover("Artist", "Album", "Song"), self.url)
        self.assertEqual(get.call_count, 2)


class ActivityTests(unittest.TestCase):
    @patch.object(discover, "_get")
    def test_plain_search_ignores_title_extras(self, get):
        found = {"artist": {"name": "Artist"}, "title": 'Song (From "A Film")', "album": {"cover_big": "https://example.com/p.jpg"}}
        get.side_effect = lambda path: {"data": [] if "track%3A" in path or "album" in path else [found]}
        self.assertEqual(discord._lookup_cover("Artist", "", "Song (with Guest)"), "https://example.com/p.jpg")

    def test_youtube_thumbnail_is_only_for_youtube_songs(self):
        self.assertEqual(discord._thumbnail("yt:dLl4PZtxia8"), "https://i.ytimg.com/vi/dLl4PZtxia8/mqdefault.jpg")
        self.assertEqual(discord._thumbnail("spotify:abc"), "")
        self.assertEqual(discord._thumbnail(""), "")

    def test_start_time_is_stable_when_rebuilt_later(self):
        # the worker rebuilds the status every few seconds from the same report; the timer must not move
        a = discord.activity_for({**SONG, "position": 30, "at": 1000.0}, 1000.0)
        b = discord.activity_for({**SONG, "position": 30, "at": 1000.0}, 1015.0)
        self.assertEqual(a["timestamps"], b["timestamps"])

    def test_ids(self):
        self.assertTrue(discord.valid_id("1234567890123456789"))
        for bad in ("", "abc", "123", None, "12345678901234 5"):
            self.assertFalse(discord.valid_id(bad))

    def test_listening_activity_with_a_progress_bar(self):
        a = discord.activity_for({**SONG, "cover_url": "https://example.com/c.jpg"}, 1000.0)
        self.assertEqual(a["type"], 2)  # "Listening to"
        self.assertEqual((a["details"], a["state"]), ("Take On Me", "a-ha"))
        self.assertEqual(a["timestamps"], {"start": 970, "end": 1195})  # 30 s in, 225 s long
        self.assertEqual(a["assets"], {"large_image": "https://example.com/c.jpg", "large_text": "Hunting High & Low"})

    def test_paused_or_nothing_clears_the_status(self):
        self.assertIsNone(discord.activity_for({**SONG, "playing": False}, 0))
        self.assertIsNone(discord.activity_for(None, 0))

    def test_short_text_is_padded_to_two_characters(self):
        self.assertEqual(len(discord._pad("X")), 2)
        self.assertEqual(discord._pad("  Hello   world "), "Hello world")

    def test_no_cover_means_no_image(self):
        self.assertEqual(discord.activity_for({**SONG, "album": ""}, 0).get("assets"), None)


@unittest.skipUnless(sys.platform == "win32", "Discord's channel is a Windows named pipe here")
class PipeTests(unittest.TestCase):
    """A fake Discord on a named pipe: the handshake, then a status, then clearing it."""

    def setUp(self):
        import ctypes
        import msvcrt

        self.name = f"vinyl-test-{os.getpid()}-{time.monotonic_ns()}"
        k = ctypes.windll.kernel32
        k.CreateNamedPipeW.restype = ctypes.c_void_p
        self.handle = k.CreateNamedPipeW(rf"\\.\pipe\{self.name}", 3, 0, 1, 65536, 65536, 0, None)
        self.assertNotEqual(self.handle, ctypes.c_void_p(-1).value)
        self.frames = []
        self.server = threading.Thread(target=self._serve, args=(k, msvcrt), daemon=True)
        self.server.start()

    def _serve(self, k, msvcrt):
        import ctypes

        k.ConnectNamedPipe(ctypes.c_void_p(self.handle), None)
        pipe = os.fdopen(msvcrt.open_osfhandle(self.handle, os.O_RDWR), "r+b", buffering=0)
        try:
            while True:
                head = pipe.read(8)
                if len(head) < 8:
                    return
                op, size = struct.unpack("<II", head)
                body = json.loads(pipe.read(size))
                self.frames.append((op, body))
                reply = {"cmd": "DISPATCH", "evt": "READY"} if op == 0 else {"cmd": "SET_ACTIVITY", "evt": None}
                data = json.dumps(reply).encode()
                pipe.write(struct.pack("<II", 1, len(data)) + data)
        except OSError:
            return

    def test_handshake_then_status_then_clear(self):
        old = discord.PIPE
        discord.PIPE = rf"\\?\pipe\{self.name}"  # (no {} in it, so every try opens this one)
        try:
            link = discord._connect("1234567890123456789")
            self.assertIsNotNone(link)
            self.assertEqual(self.frames[0], (0, {"v": 1, "client_id": "1234567890123456789"}))
            link.send(discord.activity_for(SONG, time.time()))
            link.send(None)
            link.close()
        finally:
            discord.PIPE = old
        sent = [b for op, b in self.frames if op == 1]
        self.assertEqual(sent[0]["cmd"], "SET_ACTIVITY")
        self.assertEqual(sent[0]["args"]["activity"]["details"], "Take On Me")
        self.assertIsNone(sent[1]["args"]["activity"])


if __name__ == "__main__":
    unittest.main()
