"""The AI half of lyric syncing. Runs in its own Python (the add-on's environment), so Vinyl
itself never imports PyTorch.

`--setup` downloads the models and checks the GPU. Otherwise it reads one JSON job per line on
stdin ({"path": ..., "lines": [...]}) and answers each with one JSON line on stdout: when each
line is sung ({"starts": [...], "conf": [...], "words": [[...]]}, null where a line has no words; "words" has
one start per whitespace-separated word of each line) or {"error": ...}.
"speed" is how much longer the file is than the original song (a slowed edit). A job with
"transcribe" and no lines says what it hears ({"heard": [...]}), used only to search for the
real lyrics.
"""

import json
import math
import os
import re
import subprocess
import sys

import numpy as np

# The quality level (VINYL_AI_QUALITY) picks the models: the one that hears the letters, and the one that
# separates the singing from the band. Bigger ones are more accurate, slower and need more video memory.
# The names must match LEVELS in aisync.py.
MODELS = {
    "fast": ("facebook/wav2vec2-base-960h", "htdemucs"),  # English, Apache 2.0
    "better": ("facebook/wav2vec2-large-960h-lv60-self", "htdemucs"),
    "best": ("facebook/wav2vec2-large-960h-lv60-self", "htdemucs_ft"),
    # a second large model listens alongside the first (the same letters, a different training), the two vote on
    # every frame, and every letter gets its own time for syllable by syllable lyrics
    "ultra": ("facebook/wav2vec2-large-960h-lv60-self", "htdemucs_ft", ("facebook/wav2vec2-large-960h",)),
}
LEVEL = os.environ.get("VINYL_AI_QUALITY") if os.environ.get("VINYL_AI_QUALITY") in MODELS else "fast"
REPO, SEPARATOR, *_extra = MODELS[LEVEL]
EXTRA = _extra[0] if _extra else ()  # more aligners that vote with the first
WANT_LETTERS = LEVEL == "ultra" or bool(os.environ.get("VINYL_AI_LETTERS"))  # per-letter times, for syllable by syllable lyrics
RATE = 16000
HOP = 320  # audio samples per model frame
MAX_SECONDS = 15 * 60
SPEECH = "openai/whisper-small"  # listens, to help find a song filed under another name
QUIET = 0.01  # loudness under which the "singing" is silence, where the model invents words


def words_of(line: str) -> list:
    return re.sub(r"[^A-Z' ]", " ", line.upper().replace("’", "'")).split()


def viterbi(lp, lines: list, vocab: dict):
    """CTC forced alignment of the whole song. A wildcard between lines soaks up singing that
    isn't in the lyrics. `lp` is (frames, vocabulary) log probabilities; returns per-line start
    frames and confidences (None for lines without words), the start frame of each word, and of each
    letter of each whitespace-separated word of each line (a list per word, [] when it has no letters)."""
    star, blank = -1, vocab["<pad>"]
    tokens, owner = [star], [None]
    mark: dict = {}  # token index of a word's first letter -> (line, word)
    place: dict = {}  # token index of any letter -> (line, whitespace-separated word, letter number)
    firsts = []  # per line, per whitespace-separated word: the index of its first sung word, or None
    counts = []  # per line, per whitespace-separated word: how many letters it has
    for i, line in enumerate(lines):
        words, first, owner_piece, count = [], [], [], []
        for m, piece in enumerate(line.split()):
            sung = words_of(piece)
            first.append(len(words) if sung else None)
            owner_piece += [m] * len(sung)
            count.append(sum(len(s) for s in sung))
            words.extend(sung)
        firsts.append(first)
        counts.append(count)
        if words:
            seen = [0] * len(count)
            for k, word in enumerate(words):
                if k:
                    tokens.append(vocab["|"])
                    owner.append(i)
                mark[len(tokens)] = (i, k)
                for ch in word:
                    place[len(tokens)] = (i, owner_piece[k], seen[owner_piece[k]])
                    seen[owner_piece[k]] += 1
                    tokens.append(vocab[ch])
                    owner.append(i)
            tokens.append(star)
            owner.append(None)
    frames_n, n = len(lp), len(tokens)
    starts, conf = [None] * len(lines), [None] * len(lines)
    word_at: dict = {}
    letter_at: dict = {}
    if n == 1 or frames_n < n:
        return starts, conf, [[None] * len(f) for f in firsts], [[[None] * c for c in row] for row in counts]
    wildcard = np.delete(lp, blank, 1).max(1) - 1.0
    tok = np.array(tokens)
    is_star = tok == star
    columns = np.where(is_star, 0, tok)
    size = 2 * n + 1  # blanks between every token
    skip = np.zeros(size, bool)
    skip[3::2] = tok[1:] != tok[:-1]

    def emit(t):
        e = np.full(size, lp[t, blank], np.float32)
        e[1::2] = np.where(is_star, wildcard[t], lp[t, columns])
        return e

    back = np.zeros((frames_n, size), np.int8)
    score = np.full(size, -np.inf, np.float32)
    score[:2] = emit(0)[:2]
    column = np.arange(size)
    for t in range(1, frames_n):
        choice = np.full((3, size), -np.inf, np.float32)
        choice[0] = score
        choice[1, 1:] = score[:-1]
        choice[2, 2:] = np.where(skip[2:], score[:-2], -np.inf)
        k = choice.argmax(0)
        back[t] = k
        score = choice[k, column] + emit(t)

    s = size - 1 if score[-1] >= score[-2] else size - 2
    probs: dict = {}
    for t in range(frames_n - 1, -1, -1):
        if s % 2:
            j = (s - 1) // 2
            i = owner[j]
            if j in mark:
                word_at[mark[j]] = t  # likewise the earliest frame of each word
            if j in place:
                letter_at[place[j]] = t  # and of each letter
            if i is not None:
                starts[i] = t  # walking backwards, so the last write is the earliest frame
                probs.setdefault(i, {}).setdefault(j, 0.0)
                probs[i][j] = max(probs[i][j], float(np.exp(lp[t, tokens[j]])))
        s -= int(back[t, s])
    for i, by_token in probs.items():
        conf[i] = round(sum(by_token.values()) / len(by_token), 3)
    words = [[None if k is None else word_at.get((i, k)) for k in first] for i, first in enumerate(firsts)]
    letters = [[[letter_at.get((i, m, p)) for p in range(c)] for m, c in enumerate(row)] for i, row in enumerate(counts)]
    return starts, conf, words, letters


class Models:
    def __init__(self):
        import torch
        from demucs.pretrained import get_model
        from huggingface_hub import hf_hub_download
        from transformers import Wav2Vec2ForCTC

        if not torch.cuda.is_available():
            raise RuntimeError("AI sync needs an NVIDIA graphics card that PyTorch can use.")
        self.torch = torch
        self.writer = None
        self.separator = get_model(SEPARATOR).eval()
        self.aligner = Wav2Vec2ForCTC.from_pretrained(REPO).eval().to("cuda")
        with open(hf_hub_download(REPO, "vocab.json"), encoding="utf-8") as f:
            self.vocab = json.load(f)
        self.aligners = [self.aligner]
        for repo in EXTRA:
            with open(hf_hub_download(repo, "vocab.json"), encoding="utf-8") as f:
                if json.load(f) != self.vocab:
                    continue  # it hears different letters, so its votes can't be counted
            self.aligners.append(Wav2Vec2ForCTC.from_pretrained(repo).eval().to("cuda"))

    def vocals(self, path: str, ffmpeg: str, speed: float = 1.0):
        """The song's singing alone, as 16 kHz mono, played `speed` times faster."""
        torch = self.torch
        from demucs.apply import apply_model
        from torchaudio.functional import resample

        raw = subprocess.run(
            [ffmpeg, "-v", "error", "-t", str(MAX_SECONDS), "-i", path, "-f", "f32le",
             "-ac", "2", "-ar", "44100", "-"],
            capture_output=True, check=True, stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
        wav = torch.from_numpy(np.frombuffer(raw, np.float32).reshape(-1, 2).T.copy())
        mono = wav.mean(0)
        mean, std = mono.mean(), mono.std() + 1e-8
        with torch.no_grad():
            stems = apply_model(self.separator, ((wav - mean) / std)[None], device="cuda",
                                split=True, overlap=0.1, shifts=0)[0]
        voice = stems[self.separator.sources.index("vocals")].mean(0).cpu() * std
        # labelling a lower rate as 16 kHz speeds it back up, pitch and all
        return resample(voice, 44100, round(RATE / speed / 100) * 100).numpy()

    def transcribe(self, audio) -> list:
        """The words as the model hears them, one entry per phrase."""
        if self.writer is None:
            from transformers import pipeline

            self.writer = pipeline("automatic-speech-recognition", model=SPEECH, device="cuda")
        heard = self.writer({"raw": audio, "sampling_rate": RATE}, chunk_length_s=30,
                            return_timestamps=True, generate_kwargs={"task": "transcribe"})
        lines: list = []
        for chunk in heard.get("chunks", []):
            text = " ".join(chunk["text"].split())
            if text and lines[-3:] != [text] * 3:  # not the model stuck on one phrase
                lines.append(text)
        return lines

    def emissions(self, audio):
        """Letter probabilities, in 20 s windows with 2 s of context either side."""
        torch = self.torch
        core, context = 16 * RATE, 2 * RATE
        pieces = []
        for start in range(0, len(audio), core):
            a, b = max(0, start - context), min(len(audio), start + core + context)
            part = audio[a:b]
            if len(part) < 400:
                break
            part = (part - part.mean()) / (part.std() + 1e-7)
            with torch.no_grad():
                x = torch.from_numpy(part.astype(np.float32))[None].to("cuda")
                votes = [torch.log_softmax(m(x).logits[0], -1) for m in self.aligners]
                n = min(len(v) for v in votes)
                lp = (torch.logsumexp(torch.stack([v[:n] for v in votes]), 0) - math.log(len(votes))).cpu().numpy()
            first = (start - a) // HOP
            pieces.append(lp[first:first + min(core, len(audio) - start) // HOP])
        return np.concatenate(pieces)


def main() -> None:
    out = sys.stdout
    sys.stdout = sys.stderr  # libraries print to stdout; only replies may go there

    if "--setup" in sys.argv:
        Models()
        return
    ffmpeg = sys.argv[1]
    models = None
    for line in sys.stdin:
        try:
            job = json.loads(line)
            models = models or Models()
            if job.get("transcribe"):
                audio = models.vocals(job["path"], ffmpeg, job.get("speed", 1.0))
                reply = {"heard": models.transcribe(audio)}
            else:
                speed = job.get("speed", 1.0)
                speed = RATE / (round(RATE / speed / 100) * 100)  # what `vocals` really does
                lp = models.emissions(models.vocals(job["path"], ffmpeg, speed))
                starts, conf, words, letters = viterbi(lp, job["lines"], models.vocab)
                seconds = [None if f is None else round(f * HOP / RATE * speed, 2) for f in starts]
                spoken = [[None if f is None else round(f * HOP / RATE * speed, 2) for f in row] for row in words]
                reply = {"starts": seconds, "conf": conf, "words": spoken, "q": LEVEL}
                if WANT_LETTERS:
                    reply["letters"] = [[[None if f is None else round(f * HOP / RATE * speed, 2) for f in word] for word in row]
                                        for row in letters]
        except Exception as e:  # one bad song must not stop the rest
            reply = {"error": f"{type(e).__name__}: {e}"}
        out.write(json.dumps(reply) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
