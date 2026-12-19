"""Per-word lyric timing: the aligner's word starts, and how they are kept with each line."""

import importlib.util
import unittest
from pathlib import Path

from vinyl.music import aisync

HAVE_NUMPY = importlib.util.find_spec("numpy") is not None


@unittest.skipUnless(HAVE_NUMPY, "numpy is only in the AI add-on's environment")
class AlignerTests(unittest.TestCase):
    def test_each_word_gets_its_own_start(self):
        import numpy as np

        spec = importlib.util.spec_from_file_location("aisync_worker", Path(aisync.__file__).with_name("aisync_worker.py"))
        worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(worker)
        vocab = {"<pad>": 0, "|": 1, **{c: 2 + i for i, c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ'")}}
        frames = 60
        lp = np.full((frames, len(vocab)), -8.0, np.float32)
        lp[:, 0] = -0.1  # blank unless told otherwise

        def sing(ch, a, b):
            lp[a:b, 0] = -8.0
            lp[a:b, vocab[ch]] = -0.05

        for ch, a, b in [("A", 10, 12), ("B", 13, 15), ("|", 17, 18), ("C", 20, 22), ("D", 23, 25), ("E", 40, 42), ("F", 44, 46)]:
            sing(ch, a, b)
        starts, conf, words, letters = worker.viterbi(lp, ["ab cd", "ef"], vocab)
        # within a frame (20 ms) of where each word was sung
        self.assertEqual([len(r) for r in words], [2, 1])
        for got, want in zip([*words[0], *words[1]], [10, 20, 40]):
            self.assertLessEqual(abs(got - want), 1)
        self.assertEqual(words[0][0], starts[0])  # a line starts with its first word
        self.assertEqual([[len(w) for w in row] for row in letters], [[2, 2], [2]])  # a time for every letter
        self.assertEqual(letters[0][0][0], words[0][0])  # a word starts with its first letter
        self.assertLessEqual(letters[0][0][0], letters[0][0][1])

    def test_punctuation_only_pieces_have_no_time(self):
        import numpy as np

        spec = importlib.util.spec_from_file_location("aisync_worker", Path(aisync.__file__).with_name("aisync_worker.py"))
        worker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(worker)
        vocab = {"<pad>": 0, "|": 1, **{c: 2 + i for i, c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ'")}}
        lp = np.full((5, len(vocab)), -1.0, np.float32)
        _, _, words, _ = worker.viterbi(lp, ["- ?"], vocab)  # too short and nothing to sing
        self.assertEqual(words, [[None, None]])


class MergeTests(unittest.TestCase):
    def test_lines_keep_their_word_times(self):
        lines = [{"t": None, "text": "hello there"}, {"t": None, "text": "general"}]
        out = aisync.merge(lines, [1.0, 5.0], [0.9, 0.9], [[1.0, 1.6], [5.0]])
        self.assertEqual(out[0]["w"], [1.0, 1.6])
        self.assertEqual(out[1]["w"], [5.0])

    def test_word_times_are_cleaned_up(self):
        self.assertEqual(aisync.word_times([1.0, None, 0.5], 1.0), [1.0, 1.0, 1.0])  # filled, never backwards
        self.assertIsNone(aisync.word_times([None, None, 2.0], 1.0))  # mostly unknown
        self.assertIsNone(aisync.word_times([1.0, 40.0], 1.0))  # a line can't last that long
        self.assertIsNone(aisync.word_times([], 1.0))

    def test_a_line_on_lrclib_timing_has_no_word_times(self):
        lines = [{"t": 1.0, "text": "one two"}, {"t": 5.0, "text": "three"}, {"t": 9.0, "text": "four"}]
        out = aisync.merge(lines, [1.0, 20.0, 9.0], [0.9, 0.1, 0.9], [[1.0, 1.4], [20.0], [9.0]])
        self.assertIn("w", out[0])
        self.assertNotIn("w", out[1])  # the AI's start for this one was thrown out


class LetterTests(unittest.TestCase):
    def test_letter_times_are_cleaned_up(self):
        out = aisync.letter_times([[1.0, None, 1.4], [0.5, 2.0]], 1.0)
        self.assertEqual(out, [[1.0, 1.0, 1.4], [1.4, 2.0]])  # filled, never backwards, never before the line
        self.assertIsNone(aisync.letter_times([[None, None, 2.0]], 1.0))
        self.assertEqual(aisync.letter_times([[1.0, 1.2], []], 1.0), [[1.0, 1.2], None])

    def test_merge_keeps_letter_times_beside_word_times(self):
        lines = [{"t": None, "text": "hello there"}]
        out = aisync.merge(lines, [1.0], [0.9], [[1.0, 1.6]], [[[1.0, 1.1, 1.2, 1.3, 1.4], [1.6, 1.7, 1.8, 1.9, 2.0]]])
        self.assertEqual(out[0]["w"], [1.0, 1.6])
        self.assertEqual(len(out[0]["c"][1]), 5)


class QualityTests(unittest.TestCase):
    def test_recommendation_follows_the_graphics_card(self):
        self.assertEqual(aisync.recommend(0, 0), "fast")  # unknown hardware gets the safe choice
        self.assertEqual(aisync.recommend(4096, 16), "fast")
        self.assertEqual(aisync.recommend(8151, 32), "better")
        self.assertEqual(aisync.recommend(12288, 32), "best")  # ultra only changes the display, so it is never recommended
        self.assertEqual(aisync.recommend(24576, 8), "better")  # plenty of VRAM, too little memory for "best"

    def test_levels_are_ordered_and_old_songs_count_as_fast(self):
        self.assertEqual(aisync.LEVEL_IDS, ["fast", "better", "best", "ultra"])
        self.assertEqual(aisync._rank(None), 0)
        self.assertLess(aisync._rank("fast"), aisync._rank("best"))

    def test_worker_and_app_agree_on_the_levels(self):
        text = (Path(aisync.__file__).with_name("aisync_worker.py")).read_text(encoding="utf-8")
        for level in aisync.LEVEL_IDS:
            self.assertIn(f'"{level}":', text)


if __name__ == "__main__":
    unittest.main()
