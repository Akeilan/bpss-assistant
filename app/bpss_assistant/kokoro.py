"""Kokoro-82M INT8 ONNX voice backend with Misaki Apache-2.0 English lexicons.

No GPL Python dependencies are imported: phonemes come from Misaki's Apache-2.0
gold/silver JSON dictionaries, with a plain stdin-only `espeak-ng` subprocess
fallback strictly for rare out-of-vocabulary words.
"""
import json
import os
import re
import shutil
import subprocess
import numpy as np

from . import MODELS

SAMPLE_RATE = 24000
MAX_TOKENS = 510

# Kokoro v1.0 phoneme token vocabulary (114 entries)
VOCAB = {
    ";": 1, ":": 2, ",": 3, ".": 4, "!": 5, "?": 6, "\u2014": 9, "\u2026": 10,
    '"': 11, "(": 12, ")": 13, "\u201c": 14, "\u201d": 15, " ": 16,
    "\u0303": 17, "\u02a3": 18, "\u02a5": 19, "\u02a6": 20, "\u02a8": 21,
    "\u1d5d": 22, "\uab67": 23, "A": 24, "I": 25, "O": 31, "Q": 33, "S": 35,
    "T": 36, "W": 39, "Y": 41, "\u1d4a": 42, "a": 43, "b": 44, "c": 45, "d": 46,
    "e": 47, "f": 48, "h": 50, "i": 51, "j": 52, "k": 53, "l": 54, "m": 55,
    "n": 56, "o": 57, "p": 58, "q": 59, "r": 60, "s": 61, "t": 62, "u": 63,
    "v": 64, "w": 65, "x": 66, "y": 67, "z": 68, "\u0251": 69, "\u0250": 70,
    "\u0252": 71, "\u00e6": 72, "\u03b2": 75, "\u0254": 76, "\u0255": 77,
    "\u00e7": 78, "\u0256": 80, "\u00f0": 81, "\u02a4": 82, "\u0259": 83,
    "\u025a": 85, "\u025b": 86, "\u025c": 87, "\u025f": 90, "\u0261": 92,
    "\u0265": 99, "\u0268": 101, "\u026a": 102, "\u029d": 103, "\u026f": 110,
    "\u0270": 111, "\u014b": 112, "\u0273": 113, "\u0272": 114, "\u0274": 115,
    "\u00f8": 116, "\u0278": 118, "\u03b8": 119, "\u0153": 120, "\u0279": 123,
    "\u027e": 125, "\u027b": 126, "\u0281": 128, "\u027d": 129, "\u0282": 130,
    "\u0283": 131, "\u0288": 132, "\u02a7": 133, "\u028a": 135, "\u028b": 136,
    "\u028c": 138, "\u0263": 139, "\u0264": 140, "\u03c7": 142, "\u028e": 143,
    "\u0292": 147, "\u0294": 148, "\u02c8": 156, "\u02cc": 157, "\u02d0": 158,
    "\u02b0": 162, "\u02b2": 164, "\u2193": 169, "\u2192": 171, "\u2197": 172,
    "\u2198": 173, "\u1d7b": 177,
}

# Curated Kokoro voices offered in Settings / web UI
KOKORO_VOICES = {
    "kokoro:bm_george": "George (British English, man \u2014 Kokoro)",
    "kokoro:bm_fable": "Fable (British English, man \u2014 Kokoro)",
    "kokoro:bm_daniel": "Daniel (British English, man \u2014 Kokoro)",
    "kokoro:bm_lewis": "Lewis (British English, man \u2014 Kokoro)",
    "kokoro:bf_emma": "Emma (British English, woman \u2014 Kokoro)",
    "kokoro:bf_isabella": "Isabella (British English, woman \u2014 Kokoro)",
    "kokoro:am_michael": "Michael (American English, man \u2014 Kokoro)",
    "kokoro:am_adam": "Adam (American English, man \u2014 Kokoro)",
    "kokoro:af_heart": "Heart (American English, woman \u2014 Kokoro)",
    "kokoro:af_bella": "Bella (American English, woman \u2014 Kokoro)",
}

_KOKORO_DIR = None
_SESSION = None
_VOICES = None
_LEX = {}

_TIME_RE = re.compile(r"\b(\d{1,2}):(\d{2})\b")
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+")
_TOKEN_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?|[\d]+|[.,!?;:\u2014\u2026\"()]")


def model_dir():
    return os.path.join(MODELS, "kokoro")


def available():
    d = model_dir()
    return (
        os.path.isfile(os.path.join(d, "kokoro-v1.0.int8.onnx"))
        and os.path.isfile(os.path.join(d, "voices-v1.0.bin"))
        and os.path.isfile(os.path.join(d, "gb_gold.json"))
    )


def _load_shared():
    global _KOKORO_DIR, _SESSION, _VOICES
    d = model_dir()
    if _SESSION is not None and _KOKORO_DIR == d:
        return _SESSION, _VOICES
    import onnxruntime
    opts = onnxruntime.SessionOptions()
    opts.inter_op_num_threads = 1
    opts.intra_op_num_threads = max(1, min(4, (os.cpu_count() or 2) // 2))
    _SESSION = onnxruntime.InferenceSession(
        os.path.join(d, "kokoro-v1.0.int8.onnx"),
        sess_options=opts,
        providers=["CPUExecutionProvider"],
    )
    _VOICES = np.load(os.path.join(d, "voices-v1.0.bin"))
    _KOKORO_DIR = d
    return _SESSION, _VOICES


def _lexicon(british):
    key = "gb" if british else "us"
    if key in _LEX:
        return _LEX[key]
    d = model_dir()
    gold = {}
    silver = {}
    gp = os.path.join(d, f"{key}_gold.json")
    sp = os.path.join(d, f"{key}_silver.json")
    if os.path.isfile(gp):
        with open(gp, encoding="utf-8") as f:
            gold = json.load(f)
    if os.path.isfile(sp):
        with open(sp, encoding="utf-8") as f:
            silver = json.load(f)
    _LEX[key] = (gold, silver)
    return _LEX[key]


def _pick_entry(val):
    if isinstance(val, str):
        return val
    if isinstance(val, dict):
        return val.get("DEFAULT") or next((v for v in val.values() if isinstance(v, str)), None)
    return None


def _espeak_to_kokoro(ipa):
    """Map espeak-ng IPA output to Kokoro's token alphabet for rare OOV words."""
    ipa = re.sub(r"\([^)]+\)", "", ipa).strip()
    repl = [
        ("t\u0361\u0283", "\u02a7"),
        ("d\u0361\u0292", "\u02a4"),
        ("t\u0283", "\u02a7"),
        ("d\u0292", "\u02a4"),
        ("g", "\u0261"),
        ("r", "\u0279"),
        ("e\u026a", "A"),
        ("a\u026a", "I"),
        ("\u0254\u026a", "Y"),
        ("a\u028a", "W"),
        ("o\u028a", "O"),
        ("\u0259\u028a", "Q"),
        ("\u025c\u02d0", "\u025c"),
    ]
    for a, b in repl:
        ipa = ipa.replace(a, b)
    return "".join(ch for ch in ipa if ch in VOCAB)


def _lookup_raw(word, gold, silver):
    for table in (gold, silver):
        if word in table:
            v = _pick_entry(table[word])
            if v:
                return v
        lo = word.lower()
        if lo in table:
            v = _pick_entry(table[lo])
            if v:
                return v
    return None


def _word_to_phonemes(word, british):
    gold, silver = _lexicon(british)
    p = _lookup_raw(word, gold, silver)
    if p:
        return p
    lo = word.lower()
    # Simple English morphological fallback (plurals, -ed, -ing) against gold/silver
    if lo.endswith("'s") and len(lo) > 2:
        stem = _lookup_raw(lo[:-2], gold, silver)
        if stem:
            last = stem[-1]
            suf = "\u026az" if last in "sz\u0283\u0292\u02a7\u02a4" else ("s" if last in "ptkf\u03b8" else "z")
            return stem + suf
    if lo.endswith("s") and len(lo) > 2:
        for base in (lo[:-1], lo[:-2] if lo.endswith("es") else ""):
            if not base:
                continue
            stem = _lookup_raw(base, gold, silver)
            if stem:
                last = stem[-1]
                suf = "\u026az" if last in "sz\u0283\u0292\u02a7\u02a4" else ("s" if last in "ptkf\u03b8" else "z")
                return stem + suf
    if lo.endswith("ed") and len(lo) > 3:
        for base in (lo[:-2], lo[:-1]):
            stem = _lookup_raw(base, gold, silver)
            if stem:
                last = stem[-1]
                suf = "\u026ad" if last in "td" else ("t" if last in "pkfs\u0283\u02a7\u03b8" else "d")
                return stem + suf
    if lo.endswith("ing") and len(lo) > 4:
        for base in (lo[:-3], lo[:-3] + "e"):
            stem = _lookup_raw(base, gold, silver)
            if stem:
                return stem + "\u026a\u014b"
    # Rare OOV word: safe stdin-only espeak-ng subprocess
    if shutil.which("espeak-ng"):
        ev = "en-gb" if british else "en-us"
        try:
            r = subprocess.run(
                ["espeak-ng", "-q", "--ipa", "-v", ev],
                input=word,
                capture_output=True,
                text=True,
                timeout=10,
            )
            got = _espeak_to_kokoro(r.stdout)
            if got:
                return got
        except Exception:
            pass
    return ""


def _expand_times(text):
    from .speech import number_words

    def repl(m):
        h, mn = int(m.group(1)), int(m.group(2))
        if mn == 0:
            return number_words(h) + " o'clock"
        if mn < 10:
            return f"{number_words(h)} oh {number_words(mn)}"
        return f"{number_words(h)} {number_words(mn)}"

    return _TIME_RE.sub(repl, text)


def _normalize(text):
    from .speech import spoken_letters, spoken_numbers
    text = spoken_numbers(spoken_letters(text))
    text = _expand_times(text)
    return text.strip()


def _phonemize_sentence(sent, british):
    from .speech import number_words
    out = []
    tokens = _TOKEN_RE.findall(sent)
    for tok in tokens:
        if tok in ".,!?;:\u2014\u2026\"()":
            # Attach punctuation to previous word without a space
            if out and out[-1] != " ":
                out[-1] += tok
            else:
                out.append(tok)
            continue
        if tok.isdigit():
            words = number_words(int(tok)).split()
            for w in words:
                ph = _word_to_phonemes(w, british)
                if ph:
                    out.append(ph)
            continue
        ph = _word_to_phonemes(tok, british)
        if ph:
            out.append(ph)
    return " ".join(out)


def _encode(phonemes):
    return [VOCAB[ch] for ch in phonemes if ch in VOCAB]


class KokoroVoice:
    """Drop-in replacement for speech.Voice backed by Kokoro-82M INT8 ONNX."""

    def __init__(self, name):
        self.name = name
        self.voice_id = name.split(":", 1)[1] if ":" in name else "bm_george"
        self.british = self.voice_id.startswith("b")
        self.rate = SAMPLE_RATE
        self.session = None
        self.style_table = None
        if not available():
            return
        sess, voices = _load_shared()
        if self.voice_id not in voices.files:
            return
        self.session = sess
        self.style_table = voices[self.voice_id]

    def _synth_chunk(self, ids, speed=1.0):
        ids = ids[:MAX_TOKENS]
        if not ids:
            return np.zeros(0, dtype=np.float32)
        style = self.style_table[min(len(ids), self.style_table.shape[0] - 1)]
        tokens = np.array([[0, *ids, 0]], dtype=np.int64)
        feed = {
            "tokens": tokens,
            "style": np.asarray(style, dtype=np.float32).reshape(1, 256),
            "speed": np.array([speed], dtype=np.float32),
        }
        return self.session.run(None, feed)[0].squeeze().astype(np.float32)

    def synth(self, text, length_scale=None):
        speed = 1.0 / float(length_scale) if length_scale else 1.0
        speed = max(0.5, min(2.0, speed))
        norm = _normalize(text)
        sents = [s.strip() for s in _SENT_SPLIT.split(norm) if s.strip()] or [norm]
        chunks = []
        pause = np.zeros(int(0.24 * self.rate), dtype=np.float32)
        for i, sent in enumerate(sents):
            ph = _phonemize_sentence(sent, self.british)
            ids = _encode(ph)
            if not ids:
                continue
            # Split only if an exceptionally long sentence exceeds 510 tokens
            pos = 0
            while pos < len(ids):
                part = ids[pos:pos + MAX_TOKENS]
                wav = self._synth_chunk(part, speed=speed)
                if len(wav):
                    chunks.append(wav)
                pos += MAX_TOKENS
            if i < len(sents) - 1:
                chunks.append(pause)
        if not chunks:
            return b"", self.rate
        audio = np.concatenate(chunks)
        peak = float(np.max(np.abs(audio))) or 1.0
        audio = np.clip(audio / max(peak, 0.01) * 0.92, -1.0, 1.0)
        return (audio * 32767).astype(np.int16).tobytes(), self.rate
