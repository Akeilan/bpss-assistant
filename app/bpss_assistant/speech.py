"""The assistant's voice and its chimes.

Speaking: a Piper voice (an ONNX model with its .onnx.json) run with onnxruntime. The text is turned
into phonemes by the espeak-ng program, a clause at a time with its punctuation kept, then into the
voice's phoneme ids (^, each phoneme followed by the pad _, then $), which is the input Piper voices
are trained on. Without a voice model it falls back to espeak-ng's own voice.

Playing: a WAV in the user's runtime folder, played by pw-play (or paplay); stop() ends it at once."""
import json
import math
import os
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import unicodedata
import wave

from . import MODELS

CLAUSE = re.compile(r"([^.,!?;:]+)([.,!?;:]*)")


LETTERS = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", (
    "eigh", "bee", "see", "dee", "ee", "eff", "jee", "aitch", "eye", "jay", "kay", "el", "em", "en", "oh", "pee",
    "cue", "ar", "ess", "tee", "you", "vee", "double you", "ex", "why", "zee")))


def spoken_letters(text):
    """'S, E, R, E, N' (a word spelled out: three or more single capitals in a row) -> the letters'
    names, each its own short sentence ('ess. ee. ar.'), so the voice says each letter clearly instead
    of running them into a word. Tried by ear and by Whisper: names with stops beat bare capitals and
    commas, and 'eigh' is the A least often heard as I. 'I' alone is untouched."""
    import re

    def names(m):
        parts = [p.strip() for p in m.group(1).split(",")]
        return ". " + ". ".join(LETTERS.get(p, p) for p in parts)
    return re.sub(r"\s*\b([A-Z](?:, (?:space, )?[A-Z]\b){2,})", names, text)


def spoken_numbers(text):
    """The voice reads clause by clause, splitting at commas and full stops, so '1,024' and '23.48'
    must lose theirs first: '1024', '23 point 4 8'. Times ('4:43') are left alone."""
    import re
    prev = None
    while prev != text:
        prev, text = text, re.sub(r"(\d),(\d{3})(?!\d)", r"\1\2", text)
    text = re.sub(r"(\d+)\.(\d+)", lambda m: "%s point %s" % (m.group(1), " ".join(m.group(2))), text)
    # espeak runs "one hundred" into one word ("wʌnhʌndɹɪd"), and the voice garbles long numbers made
    # of it: 100 and up go to words here, with real spaces. Clock times keep their digits.
    return re.sub(r"(?<![\d:])(\d{3,12})(?![\d:])", lambda m: number_words(int(m.group(1))), text)


_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen " \
        "sixteen seventeen eighteen nineteen".split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def number_words(n):
    """1625 -> 'one thousand six hundred twenty five' (American, no 'and')."""
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else " " + _ONES[n % 10])
    if n < 1000:
        return _ONES[n // 100] + " hundred" + ("" if n % 100 == 0 else " " + number_words(n % 100))
    for size, word in ((10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand")):
        if n >= size:
            return number_words(n // size) + " " + word + ("" if n % size == 0 else " " + number_words(n % size))
    return str(n)


def player_env():
    """The players read numbers in the desktop's format: under a decimal comma (nl_NL, de_DE...)
    pw-play takes "--volume 0.90" as 0, and the voice is silent. They get C's numbers."""
    env = dict(os.environ, LC_NUMERIC="C")
    if env.get("LC_ALL"):
        env["LANG"] = env.pop("LC_ALL")
    return env


def _runtime():
    d = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir(), "bpss-assistant")
    os.makedirs(d, exist_ok=True)
    return d


def voices():
    """Installed Piper voices: names like en_US-ljspeech-medium."""
    d = os.path.join(MODELS, "piper")
    try:
        return sorted(f[:-5] for f in os.listdir(d) if f.endswith(".onnx"))
    except OSError:
        return []


def split_name(name):
    """'en_US-libritts_r-medium:42' -> ('en_US-libritts_r-medium', 42): a reader of a many-voice model."""
    base, _, sid = (name or "").partition(":")
    return base, (int(sid) if sid.isdigit() else None)


class Voice:
    def __init__(self, name):
        self.name = name
        self.session = None
        name, self.speaker = split_name(name)
        path = os.path.join(MODELS, "piper", name + ".onnx")
        if os.path.isfile(path) and os.path.isfile(path + ".json"):
            with open(path + ".json", encoding="utf-8") as f:
                self.cfg = json.load(f)
            import onnxruntime
            opts = onnxruntime.SessionOptions()
            opts.inter_op_num_threads = 1
            opts.intra_op_num_threads = max(1, min(4, (os.cpu_count() or 2) // 2))
            self.session = onnxruntime.InferenceSession(path, sess_options=opts, providers=["CPUExecutionProvider"])
            self.rate = int(self.cfg["audio"]["sample_rate"])
            self.ids = self.cfg["phoneme_id_map"]
            self.espeak_voice = self.cfg.get("espeak", {}).get("voice", "en-us")
            inf = self.cfg.get("inference", {})
            self.scales = [inf.get("noise_scale", 0.667), inf.get("length_scale", 1.0), inf.get("noise_w", 0.8)]
            self.speakers = int(self.cfg.get("num_speakers") or 1)
            if self.speakers > 1 and self.speaker is None:
                self.speaker = 0

    def phonemes(self, text):
        text = spoken_numbers(spoken_letters(text))
        out = []
        for words, punct in CLAUSE.findall(text):
            if not words.strip():
                continue
            r = subprocess.run(["espeak-ng", "-q", "--ipa", "-v", self.espeak_voice, words],
                               capture_output=True, text=True, timeout=20)
            ph = " ".join(r.stdout.split())
            ph = re.sub(r"\([^)]+\)", "", ph)       # language-switch flags
            out.append(ph + (punct[:1] if punct else "") + " ")
        return list(unicodedata.normalize("NFD", "".join(out).strip()))

    def to_ids(self, phonemes):
        ids = list(self.ids["^"]) + list(self.ids["_"])
        for p in phonemes:
            if p in self.ids:
                ids += self.ids[p] + self.ids["_"]
        return ids + list(self.ids["$"])

    def synth(self, text, length_scale=None):
        """16-bit mono samples (bytes) and the sample rate."""
        import numpy as np
        ids = self.to_ids(self.phonemes(text))
        scales = list(self.scales)
        if length_scale:
            scales[1] = length_scale
        feed = {"input": np.array([ids], dtype=np.int64),
                "input_lengths": np.array([len(ids)], dtype=np.int64),
                "scales": np.array(scales, dtype=np.float32)}
        if self.speakers > 1:
            feed["sid"] = np.array([min(self.speaker or 0, self.speakers - 1)], dtype=np.int64)
        audio = self.session.run(None, feed)[0].squeeze()
        peak = float(np.max(np.abs(audio))) or 1.0
        audio = np.clip(audio / max(peak, 0.01) * 0.92, -1, 1)
        return (audio * 32767).astype(np.int16).tobytes(), self.rate


def write_wav(path, pcm, rate):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)


def tone(notes, rate=22050, volume=0.35):
    """A chime: (frequency, seconds) notes, each a soft bell (quick attack, long decay)."""
    out = bytearray()
    for f, secs in notes:
        n = int(rate * secs)
        for i in range(n):
            t = i / rate
            env = min(1.0, t / 0.01) * math.exp(-3.2 * t / secs)
            s = math.sin(2 * math.pi * f * t) * 0.8 + math.sin(2 * math.pi * f * 2 * t) * 0.2
            out += struct.pack("<h", int(32767 * volume * env * s))
    return bytes(out)


CHIMES = {
    "wake": [(880, 0.12), (1318.5, 0.22)],                        # rising: listening
    "done": [(1318.5, 0.12), (880, 0.2)],                         # falling: heard you
    "alert": [(1046.5, 0.25), (1318.5, 0.25), (1568, 0.5)],       # a timer or reminder
    "error": [(440, 0.18), (330, 0.3)],
}


class Speaker:
    """Says things and plays chimes, one at a time, on its own thread."""

    def __init__(self, settings):
        self.settings = settings
        self.voice = None
        self.proc = None
        self.lock = threading.Lock()
        self.cancel = threading.Event()
        self._voice_name = None

    def _voice(self):
        name = self.settings.get("voice")
        if self._voice_name != name:
            self._voice_name = name
            try:
                self.voice = Voice(name) if name else None
                if self.voice is not None and self.voice.session is None:
                    self.voice = None
            except Exception:       # noqa: BLE001 — a broken voice falls back to espeak-ng
                self.voice = None
        return self.voice

    def warm(self):
        threading.Thread(target=self._voice, daemon=True).start()

    def _play_file(self, path):
        vol = max(0.0, min(1.5, float(self.settings.get("volume", 0.9))))
        out = self.settings.get("speaker") or ""
        if shutil.which("pw-play"):
            cmd = ["pw-play", "--volume", "%.2f" % vol] + (["--target", out] if out else []) + [path]
        elif shutil.which("paplay"):
            cmd = ["paplay", "--volume", str(int(65536 * vol))] + (["--device=" + out] if out else []) + [path]
        else:
            return
        from .hearing import log
        with self.lock:
            if self.cancel.is_set():
                log("speech: cancelled before playing", os.path.basename(path))
                return
            self.proc = proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=player_env())
        try:
            err = proc.communicate()[1]
            log("speech: played %s (%d bytes), exit %s%s" % (os.path.basename(path), os.path.getsize(path),
                proc.returncode, (": " + err.decode(errors="replace").strip()[:200]) if err else ""))
        finally:
            self.proc = None

    def chime(self, which):
        if not self.settings.get("chime", True) and which in ("wake", "done"):
            return
        path = os.path.join(_runtime(), "chime-%s.wav" % which)
        if not os.path.exists(path):
            write_wav(path, tone(CHIMES[which]), 22050)
        self._play_file(path)

    def say(self, text):
        """Speak and wait until done (call from a worker thread)."""
        self.cancel.clear()
        v = self._voice()
        path = os.path.join(_runtime(), "say-%d.wav" % threading.get_ident())
        if v is not None:
            pcm, rate = v.synth(text)
            write_wav(path, pcm, rate)
        elif shutil.which("espeak-ng"):
            subprocess.run(["espeak-ng", "-v", "en-us", "-w", path, text], timeout=30)
        else:
            return
        self._play_file(path)
        try:
            os.remove(path)
        except OSError:
            pass

    def stop(self):
        self.cancel.set()
        with self.lock:
            p = self.proc
        if p is not None:
            try:
                p.terminate()
            except OSError:
                pass

    def ready(self):
        self.cancel.clear()
