import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from vinyl.base import db, qr, store
from vinyl.server import routes
from vinyl.system import remote


class QrTests(unittest.TestCase):
    def test_codes_decode_back_to_their_text(self):
        try:
            import cv2
            import numpy as np
        except ImportError:
            self.skipTest("OpenCV isn't installed to read the codes back")
        det = cv2.QRCodeDetector()
        for text in ("hi", "http://192.168.1.23:54321/r/AbCdEfGhIjKlMnOpQrStUv/", "http://10.0.0.5:8735/r/" + "x" * 80):
            m = qr.matrix(text)
            n = len(m)
            img = np.full(((n + 8) * 8,) * 2, 255, np.uint8)
            for y, row in enumerate(m):
                for x, dark in enumerate(row):
                    if dark:
                        img[(y + 4) * 8:(y + 5) * 8, (x + 4) * 8:(x + 5) * 8] = 0
            self.assertEqual(det.detectAndDecode(img)[0], text)

    def test_too_long_text_is_refused(self):
        with self.assertRaises(ValueError):
            qr.matrix("x" * 400)

    def test_svg_has_a_quiet_zone(self):
        out = qr.svg("hello")
        self.assertIn('viewBox="0 0 29 29"', out)  # version 1 is 21 modules, plus 4 on each side


class RemoteTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="vinyl-test-"))
        os.environ["MUSIC_HOME"] = str(self.home)
        store.reset_paths()
        db.reset()
        (store.paths().library / "A - B.mp3").write_bytes(b"0123456789" * 100)
        remote.stop()
        remote.start(lambda host, port: routes.make_remote_server("127.0.0.1", port))
        self.base = f"http://127.0.0.1:{remote._server.server_address[1]}/r/{remote._token}/"

    def tearDown(self):
        remote.stop()
        db.reset()
        shutil.rmtree(self.home, ignore_errors=True)
        os.environ.pop("MUSIC_HOME", None)
        store.reset_paths()

    def get(self, url, headers=None):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}), timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, b""

    def test_only_the_secret_address_works(self):
        port = remote._server.server_address[1]
        self.assertEqual(self.get(f"http://127.0.0.1:{port}/")[0], 404)
        self.assertEqual(self.get(f"http://127.0.0.1:{port}/api/library")[0], 404)  # none of the app's own routes
        self.assertEqual(self.get(f"http://127.0.0.1:{port}/r/wrong/state")[0], 404)
        self.assertEqual(self.get(self.base + "state")[0], 200)

    def test_the_page_and_a_song_with_ranges_are_served(self):
        self.assertEqual(self.get(self.base)[0], 200)
        status, body = self.get(self.base + "audio/A%20-%20B.mp3", {"Range": "bytes=10-19"})
        self.assertEqual((status, body), (206, b"0123456789"))
        self.assertEqual(self.get(self.base + "audio/..%2Fsecret.txt")[0], 404)

    def test_no_uploads_or_other_posts(self):
        req = urllib.request.Request(self.base.replace("/r/", "/api/upload?name=x#/r/"), data=b"x", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(e.exception.code, 404)

    def test_state_commands_and_the_window_poll(self):
        remote.push_state({"id": "A - B.mp3", "title": "B", "playing": True, "position": 5, "duration": 100})
        got = json.loads(self.get(self.base + "state?c=p1&out=1")[1])
        self.assertEqual(got["title"], "B")
        self.assertGreaterEqual(got["position"], 5)  # brought up to date while it plays
        self.assertTrue(remote.status()["output"])  # this phone says it plays the sound
        req = urllib.request.Request(self.base + "cmd", data=json.dumps({"cmd": "seek", "to": 42, "evil": 1}).encode(), method="POST")
        urllib.request.urlopen(req, timeout=5).read()
        req = urllib.request.Request(self.base + "cmd", data=json.dumps({"cmd": "format-c"}).encode(), method="POST")
        urllib.request.urlopen(req, timeout=5).read()
        polled = remote.wait_commands(-1, 1)
        self.assertEqual(polled["cmds"], [{"cmd": "seek", "to": 42}])  # unknown commands and extra fields are dropped

    def test_a_phone_that_stops_asking_stops_counting(self):
        self.get(self.base + "state?c=gone&out=1")
        self.assertEqual(remote.status()["phones"], 1)
        remote._phones["gone"] = (remote._phones["gone"][0] - 60, True)
        self.assertEqual((remote.status()["phones"], remote.status()["output"]), (0, False))

    def test_stopping_closes_it(self):
        remote.stop()
        self.assertFalse(remote.enabled())
        with self.assertRaises(OSError):
            urllib.request.urlopen(self.base + "state", timeout=2)


if __name__ == "__main__":
    unittest.main()
