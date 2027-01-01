import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from vinyl import library
from vinyl.base import db, store, util
from vinyl.music import aisync, download, lyrics
from vinyl.server import routes
from vinyl.system import control, deps, thumbbar


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="vinyl-test-"))
        os.environ["MUSIC_HOME"] = str(self.home)
        store.reset_paths()
        db.reset()
        self.lib = store.paths().library

    def tearDown(self):
        db.reset()
        shutil.rmtree(self.home, ignore_errors=True)
        os.environ.pop("MUSIC_HOME", None)
        store.reset_paths()

    def test_a_song_whose_file_is_in_use_keeps_its_details(self):
        song = self.lib / "A - B.mp3"
        song.write_bytes(b"x")
        library.save_playlists([{"id": "p", "name": "P", "track_ids": [song.name]}])
        with mock.patch.object(library, "_remove_if_file", return_value=False):
            self.assertEqual(library.delete_tracks([song.name]), 0)
        self.assertEqual(library.load_playlists()[0]["track_ids"], [song.name])
        self.assertEqual(library.delete_tracks([song.name]), 1)
        self.assertEqual(library.load_playlists()[0]["track_ids"], [])

    def test_names_come_from_the_filename_and_metadata_wins(self):
        song = self.lib / "Artist - Title.mp3"
        self.assertEqual(library.name_fields(song, {}), ("Title", "Artist"))
        self.assertEqual(library.name_fields(song, {song.name: {"title": "T2"}}), ("T2", "Artist"))
        self.assertEqual(library.name_fields(self.lib / "Loose.mp3", {}), ("Loose", ""))

    def test_filenames_are_sanitized(self):
        self.assertEqual(util.sanitize_filename('AC/DC: "Back?"'), "AC_DC_ _Back__")
        self.assertEqual(util.sanitize_filename("   "), "track")

    def test_ids_cannot_leave_the_library(self):
        for bad in ("", "..", "../data/likes.json", "a/b.mp3", "a\\b.mp3", "C:\\x.mp3"):
            self.assertIsNone(library.safe_track_path(bad), bad)
        self.assertIsNotNone(library.safe_track_path("song.mp3"))

    def test_broken_json_falls_back_to_the_backup(self):
        path = store.paths().data / "scratch.json"
        store.write_json(path, [1])
        store.write_json(path, [1, 2])
        path.write_text("{not json", encoding="utf-8")
        self.assertEqual(store.read_arr(path), [1])
        self.assertTrue(path.with_name("scratch.json.corrupt").exists())

    def test_plays_are_counted_and_appended_to_history(self):
        self.assertEqual(library.record_play("a.mp3"), 1)
        self.assertEqual(library.record_play("a.mp3"), 2)
        self.assertEqual([e["id"] for e in library.load_history()], ["a.mp3", "a.mp3"])
        self.assertEqual(db.connection().execute("SELECT COUNT(*) FROM history").fetchone()[0], 2)

    def test_deleting_scrubs_every_record(self):
        for name in ("a.mp3", "b.mp3"):
            (self.lib / name).write_bytes(b"x")
        playlist = library.create_playlist_record("P")
        for name in ("a.mp3", "b.mp3"):
            library.add_track_to_playlist_record(playlist["id"], name)
        library.set_liked("a.mp3", True)
        library.record_play("a.mp3")
        self.assertEqual(library.delete_tracks(["a.mp3", "../x"]), 1)
        self.assertEqual(library.load_playlists()[0]["track_ids"], ["b.mp3"])
        self.assertEqual(library.load_likes(), [])
        self.assertEqual(library.load_history(), [])
        self.assertNotIn("a.mp3", library.load_stats())

    def test_source_keys(self):
        self.assertEqual(library.source_key("https://youtu.be/abcdefghijk"), "yt:abcdefghijk")
        self.assertEqual(library.source_key("https://open.spotify.com/intl-de/track/Ab12"), "spotify:Ab12")
        self.assertIsNone(library.source_key("https://example.com"))

    def test_json_stores_are_lifted_into_the_database(self):
        data = store.paths().data
        data.mkdir(parents=True, exist_ok=True)
        (data / "stats.json").write_text(json.dumps({"a.mp3": 3, "b.mp3": 1}), encoding="utf-8")
        (data / "durations.json").write_text(json.dumps({"a.mp3": [100.0, 42.5]}), encoding="utf-8")
        (data / "loudness.json").write_text(
            json.dumps({"a.mp3": {"mtime": 100.0, "lufs": -10.0, "peak": -1.0}}), encoding="utf-8"
        )
        (data / "metadata.json").write_text(
            json.dumps({"a.mp3": {"title": "A", "artist": "X", "album_checked": True}}), encoding="utf-8"
        )
        (data / "sources.json").write_text(json.dumps({"yt:abc": "a.mp3"}), encoding="utf-8")
        (data / "likes.json").write_text(json.dumps([{"id": "a.mp3", "at": 1.0}]), encoding="utf-8")
        (data / "history.jsonl").write_text('{"id": "a.mp3", "at": 1.0}\n{"id": "b.mp3", "at": 2.0}\n', encoding="utf-8")

        conn = db.connection()
        self.assertEqual(dict(conn.execute("SELECT track_id, count FROM plays").fetchall()), {"a.mp3": 3, "b.mp3": 1})
        self.assertEqual(conn.execute("SELECT seconds FROM durations WHERE track_id='a.mp3'").fetchone()[0], 42.5)
        self.assertEqual(conn.execute("SELECT lufs FROM loudness WHERE track_id='a.mp3'").fetchone()[0], -10.0)
        meta_row = conn.execute("SELECT title, artist, album_checked FROM meta WHERE track_id='a.mp3'").fetchone()
        self.assertEqual((meta_row[0], meta_row[1], meta_row[2]), ("A", "X", 1))
        self.assertEqual(conn.execute("SELECT track_id FROM sources WHERE source_key='yt:abc'").fetchone()[0], "a.mp3")
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM likes").fetchone()[0], 1)
        self.assertEqual([r[0] for r in conn.execute("SELECT track_id FROM history ORDER BY id").fetchall()], ["a.mp3", "b.mp3"])
        # Originals moved aside, so a second open does not do the work again.
        self.assertFalse((data / "stats.json").exists())
        self.assertTrue((data / "stats.json.migrated").exists())


if __name__ == "__main__":
    unittest.main()

    def test_playlist_changes_change_the_signature(self):
        before = library.library_sig()
        library.create_playlist_record("New")
        self.assertNotEqual(library.library_sig(), before)


class LocalServerTests(unittest.TestCase):
    def test_other_websites_are_refused(self):
        ok = routes.from_this_app
        self.assertTrue(ok({"Host": "127.0.0.1:8735"}))
        self.assertTrue(ok({"Host": "127.0.0.1:8735", "Origin": "http://127.0.0.1:8735"}))
        self.assertFalse(ok({"Host": "127.0.0.1:8735", "Origin": "https://example.com"}))
        self.assertFalse(ok({"Host": "127.0.0.1:8735", "Origin": "null"}))
        self.assertFalse(ok({"Host": "evil.example:8735"}))

    def test_a_command_nobody_collects_is_dropped(self):
        self.assertIsNone(control.send({"cmd": "pause"}, timeout=0.01))
        self.assertEqual(control.take(0), [])


class LyricsTests(unittest.TestCase):
    def test_titles_and_artists_are_cleaned_for_lookup(self):
        self.assertEqual(lyrics.clean_title("Song (feat. X) - Remastered 2011"), "Song")
        self.assertEqual(lyrics.first_artist("A & B feat. C"), "A")

    def test_timed_lines_are_parsed_and_sorted(self):
        self.assertEqual(
            lyrics.parse_lrc("[00:12.50]second\n[00:01.00][00:20.00]twice\nno stamp"),
            [{"t": 1.0, "text": "twice"}, {"t": 12.5, "text": "second"}, {"t": 20.0, "text": "twice"}],
        )

    def test_the_closest_length_with_timed_lyrics_is_picked(self):
        def entry(duration, synced):
            return {"trackName": "Song", "artistName": "A", "duration": duration, "plainLyrics": "x", "syncedLyrics": synced}

        results = [entry(200, ""), entry(201, "[00:01.00]x"), entry(240, "[00:01.00]x")]
        best, diff, tier = lyrics.pick(results, ["Song"], ["A"], 200)
        self.assertEqual((best["duration"], tier), (201, "exact"))
        self.assertIsNone(lyrics.pick(results, ["Other"], ["A"], 200))


class AiSyncTests(unittest.TestCase):
    LINES = [{"t": 10.0, "text": "one"}, {"t": 20.0, "text": "two"}, {"t": 25.0, "text": ""},
             {"t": 30.0, "text": "three"}, {"t": 40.0, "text": "four"}]

    def test_ai_timing_replaces_lrclib_and_wordless_lines_shift_with_it(self):
        out = aisync.merge(self.LINES, [12.0, 22.1, None, 31.9, 42.0], [0.3] * 5)
        self.assertEqual([line["t"] for line in out], [12.0, 22.1, 27.0, 31.9, 42.0])

    def test_one_stray_line_keeps_lrclib_timing(self):
        out = aisync.merge(self.LINES, [12.0, 22.0, None, 90.0, 42.0], [0.3, 0.3, None, 0.1, 0.3])
        self.assertEqual([line["t"] for line in out], [12.0, 22.0, 27.0, 32.0, 42.0])

    def test_a_wild_line_keeps_lrclib_timing_however_confident(self):
        out = aisync.merge(self.LINES, [12.0, 22.0, None, 21.0, 42.0], [0.9] * 5)
        self.assertEqual([line["t"] for line in out], [12.0, 22.0, 27.0, 32.0, 42.0])

    def test_a_song_that_mostly_disagrees_is_left_alone(self):
        self.assertIsNone(aisync.merge(self.LINES, [3.0, 50.0, None, 61.0, 99.0], [0.9] * 5))

    def test_a_tool_windows_will_not_follow_is_passed_over(self):
        with mock.patch.object(Path, "is_file", side_effect=OSError(448, "untrusted mount point")):
            self.assertFalse(deps._has_tool(Path("anywhere")))

    def test_edit_words_are_dropped_to_find_the_original(self):
        self.assertEqual(aisync.original_names("Titanium (Slowed)", "TRUE CHAD")[0], ("Titanium", "TRUE CHAD"))
        self.assertEqual(aisync.original_names("pastel ghost - iris (slowed + reverb)", "sloowee")[0], ("iris", "pastel ghost"))
        self.assertEqual(aisync.original_names("Song sped up", "A")[0], ("Song", "A"))
        self.assertIn(("Please Me", ""), aisync.original_names("Titanium x Please Me (Slowed)", "A"))

    def test_a_song_found_by_ear_must_contain_what_was_sung(self):
        heard = ["shoot me down but I won't fall", "I am titanium", "shoot me down but I won't fall", "nothing to lose, fire away"]
        self.assertGreater(aisync.overlap(heard, "You shoot me down but I won't fall, I am titanium, nothing to lose, fire away"), 0.9)
        self.assertLess(aisync.overlap(heard, "completely different words about another evening entirely"), 0.2)
        self.assertIn("me down but i", aisync.phrases_heard(heard))

    def test_untimed_lyrics_need_confidence(self):
        lines = [{"t": None, "text": "one"}, {"t": None, "text": ""}, {"t": None, "text": "two"}]
        self.assertEqual([x["t"] for x in aisync.merge(lines, [5.0, None, 9.0], [0.4, None, 0.4])], [5.0, 5.0, 9.0])
        self.assertIsNone(aisync.merge(lines, [5.0, None, 9.0], [0.1, None, 0.1]))


class SpotifyAndYoutubeTests(unittest.TestCase):
    def test_youtube_fields_drop_the_repeated_artist(self):
        self.assertEqual(download.youtube_track_fields({"title": "Band - Song", "channel": "Band"}), ("Song", "Band"))

    def test_missing_tools_are_explained(self):
        self.assertTrue(deps.friendly("Postprocessing: ffprobe and ffmpeg not found").startswith("ffmpeg is missing"))
        self.assertEqual(deps.friendly("HTTP Error 403"), "HTTP Error 403")


class TaskbarTests(unittest.TestCase):
    def test_button_clicks_are_recognised(self):
        clicked = lambda ident: (0x1800 << 16) | ident
        self.assertEqual(thumbbar.event_for(0x0111, clicked(thumbbar.ID_PLAY)), "play_pause")
        self.assertEqual(thumbbar.event_for(0x0111, clicked(thumbbar.ID_LIKE)), "like")
        self.assertIsNone(thumbbar.event_for(0x0111, thumbbar.ID_PLAY))

    def test_glyphs_are_drawn_where_expected(self):
        def alpha(glyph, x, y):
            return thumbbar.render(glyph)[(y * thumbbar.SIZE + x) * 4 + 3]

        self.assertGreater(alpha("play", 16, 16), 200)
        self.assertLess(alpha("pause", 16, 16), 100)
        self.assertGreater(alpha("heart_on", 16, 14), 200)
        self.assertLess(alpha("heart", 16, 14), 100)
        self.assertLess(alpha("repeat", 16, 16), 100)
        self.assertGreater(alpha("repeat_one", 16, 16), 200)
