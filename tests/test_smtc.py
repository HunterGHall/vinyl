"""The Windows media overlay must never get in the way: unavailable or not started, everything is a quiet no-op."""

import unittest
from unittest import mock

from vinyl.system import mediakeys, smtc


class OverlayTests(unittest.TestCase):
    def test_updates_before_start_do_nothing(self):
        with mock.patch.object(smtc, "_s", None):
            smtc.update("Song", "Artist", "Album", "", True, 1.0, 100.0)  # must not raise
            smtc.clear()
            self.assertFalse(smtc.enabled())

    def test_start_returns_false_when_the_libraries_are_missing(self):
        with mock.patch.object(smtc, "_s", None), mock.patch.dict("sys.modules", {"winrt.windows.foundation": None}):
            self.assertFalse(smtc.start())

    def test_overlay_presses_reach_the_page_and_turn_polling_on(self):
        mediakeys._queue.clear()
        mediakeys.enable()
        mediakeys.push("next")
        self.assertTrue(mediakeys.enabled())
        self.assertEqual(mediakeys.wait(0.01), ["next"])


if __name__ == "__main__":
    unittest.main()


class BrowserArgsTests(unittest.TestCase):
    def test_ours_replace_inherited_ones_and_others_stay(self):
        from vinyl.system.desktop import browser_args

        inherited = "--autoplay-policy=no-user-gesture-required --some-other-flag"
        ours = "--autoplay-policy=no-user-gesture-required --disable-features=MediaSessionService"
        self.assertEqual(browser_args(inherited, ours), "--some-other-flag " + ours)
        self.assertEqual(browser_args("", ours), ours)
