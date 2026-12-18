"""Artist profiles: the biography must come from a page about the musician, not a namesake."""

import json
import unittest
from unittest import mock

from vinyl.base import util
from vinyl.music import discover


def page(title, description, extract="Some text. " * 5, kind="standard"):
    return json.dumps({"type": kind, "title": title, "description": description, "extract": extract,
                       "content_urls": {"desktop": {"page": f"https://en.wikipedia.org/wiki/{title}"}}})


class ProfileTests(unittest.TestCase):
    def fetch(self, pages, deezer):
        def fake(url, timeout=15, retries=1):
            if "api.deezer.com" in url:
                return json.dumps({"data": deezer})
            title = util.unquote(url.rsplit("/", 1)[1]).replace("_", " ")
            if title in pages:
                return pages[title]
            raise util.HttpError("HTTP Error 404", 404)

        with mock.patch.object(util, "http_get_text", fake):
            discover._cache.clear()
            return discover.profile("Adele")

    def test_takes_the_musician_page_and_the_deezer_photo(self):
        out = self.fetch({"Adele": page("Adele", "English singer and songwriter")},
                         [{"id": 5, "name": "Adele", "picture_xl": "http://x/p.jpg", "nb_fan": 9_000_000, "nb_album": 4}])
        self.assertEqual(out["picture"], "http://x/p.jpg")
        self.assertTrue(out["bio"].startswith("Some text."))
        self.assertEqual(out["fans"], 9_000_000)

    def test_a_page_about_something_else_is_skipped(self):
        out = self.fetch({"Adele": page("Adele", "Place in Georgia, United States", "Adele is a city in Georgia."),
                          "Adele (singer)": page("Adele (singer)", "English singer")}, [])
        self.assertIn("Some text", out["bio"])

    def test_a_disambiguation_page_is_skipped(self):
        out = self.fetch({"Adele": page("Adele", "singer or band", kind="disambiguation")}, [])
        self.assertIsNone(out["bio"])

    def test_a_tiny_namesake_gets_no_photo(self):
        out = self.fetch({}, [{"id": 9, "name": "Adele", "picture_xl": "http://x/q.jpg", "nb_fan": 40}])
        self.assertIsNone(out["picture"])

    def test_long_summaries_end_on_a_sentence(self):
        text = "A sentence here. " * 80
        self.assertTrue(discover._short(text).endswith("."))
        self.assertLessEqual(len(discover._short(text)), discover.BIO_CHARS)


if __name__ == "__main__":
    unittest.main()
