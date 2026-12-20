import unittest
from unittest.mock import Mock, patch

from vinyl.music import download


class DownloadRetryTests(unittest.TestCase):
    failure = "unable to download video data: HTTP Error 403: Forbidden"

    @patch.object(download.time, "sleep")
    @patch.object(download, "_run_ytdlp_once")
    def test_recovers_with_same_job(self, run, sleep):
        job = Mock()
        run.side_effect = [download.DownloadFailed(self.failure), {"id": "song"}]
        self.assertEqual(download._run_ytdlp("song", job), {"id": "song"})
        self.assertEqual(run.call_count, 2)
        run.assert_called_with("song", job)
        sleep.assert_called_once()

    @patch.object(download.time, "sleep")
    @patch.object(download, "_run_ytdlp_once")
    def test_stops_after_one_retry(self, run, sleep):
        run.side_effect = download.DownloadFailed(self.failure)
        with self.assertRaises(download.DownloadFailed):
            download._run_ytdlp("song", None)
        self.assertEqual(run.call_count, 2)

    @patch.object(download, "_run_ytdlp_once")
    def test_other_errors_are_not_retried(self, run):
        run.side_effect = download.DownloadFailed("Video unavailable")
        with self.assertRaises(download.DownloadFailed):
            download._run_ytdlp("song", None)
        run.assert_called_once()
