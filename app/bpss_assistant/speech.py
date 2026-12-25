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

from . import MODELS, store

CLAUSE = re.compile(r"([^.,!?;:]+)([.,!?;:]*)")


LETTERS = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ", (
    "eigh", "bee", "see", "dee", "ee", "eff", "jee", "aitch", "eye", "jay", "kay", "el", "em", "en", "oh", "pee",
    "cue", "ar", "ess", "tee", "you", "vee", "double you", "ex", "why", "zee")))


SPELLED = re.compile(r"\s*\b([A-Z](?:, (?:space, )?[A-Z]\b){2,})")


def _trimmed(a, rate, end_only=False, floor=0.03, keep=0.03):
    """The samples without the silence around the sound (or only after it), keep seconds kept."""
    import numpy as np
    if not len(a):
        return a
    loud = np.nonzero(np.abs(a.astype(np.int32)) > floor * 32767)[0]
    if not len(loud):
        return a[:0]
    k = int(keep * rate)
    start = 0 if end_only else max(0, loud[0] - k)
    return a[start:min(len(a), loud[-1] + k)]


def _voiced_start(a, after):
    """Where the sound in a starts again at or after index after."""
    import numpy as np
    loud = np.nonzero(np.abs(a[after:].astype(np.int32)) > 0.03 * 32767)[0]
    return after + int(loud[0]) if len(loud) else after


def _voiced_end(a):
    """Where the sound in a ends (the index after its last loud sample)."""
    import numpy as np
    loud = np.nonzero(np.abs(a.astype(np.int32)) > 0.03 * 32767)[0]
    return int(loud[-1]) + 1 if len(loud) else 0


# letters an American voice says better from sounds given directly (by ear, the user's choice):
# A as "eiy" (plain "eɪ" comes out a clipped blip), L as "eyll" ("ɛɪl"), O as "owe" (gliding out: "oʊu"),
# E as "sea" without the s (a soft catch before it: "ʔiː")
LETTER_SOUNDS = {"eigh": "ˈeɪi", "el": "ˈɛɪl", "oh": "ˈoʊu", "ee": "ʔˈiː"}


def spoken_letters(text):
    """'S, E, R, E, N' (a word spelled out: three or more single capitals in a row) -> the letters'
    names, each its own short sentence ('ess. ee. ar.'), so the voice says each letter clearly instead
    of running them into a word. Tried by ear and by Whisper: names with stops beat bare capitals and
    commas, and 'eigh' is the A least often heard as I. 'I' alone is untouched."""
    import re

    def names(m):
        parts = [p.strip() for p in m.group(1).split(",")]
        return ". " + ". ".join(LETTERS.get(p, p) for p in parts)
    return SPELLED.sub(names, text)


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


VOICE_NAMES = {"kokoro:bm_george": "George (British English, man \u2014 Kokoro)",
               "kokoro:bm_fable": "Fable (British English, man \u2014 Kokoro)",
               "kokoro:bm_daniel": "Daniel (British English, man \u2014 Kokoro)",
               "kokoro:bm_lewis": "Lewis (British English, man \u2014 Kokoro)",
               "kokoro:bf_emma": "Emma (British English, woman \u2014 Kokoro)",
               "kokoro:bf_isabella": "Isabella (British English, woman \u2014 Kokoro)",
               "kokoro:am_michael": "Michael (American English, man \u2014 Kokoro)",
               "kokoro:am_adam": "Adam (American English, man \u2014 Kokoro)",
               "kokoro:af_heart": "Heart (American English, woman \u2014 Kokoro)",
               "kokoro:af_bella": "Bella (American English, woman \u2014 Kokoro)",
               "en_US-ljspeech-medium": "Linda (American English, woman)",
               "en_US-norman-medium": "Norman (American English, man)",
               "en_GB-northern_english_male-medium": "Northern (British English, man)",
               "en_GB-aru-medium:8": "Arthur (British English, man)",     # ARU reader 12, picked by ear
               "en_GB-aru-medium:3": "Albert (British English, man)"}     # ARU reader 01, picked by ear


def _many(model):
    """Whether a Piper model holds many readers (they're offered one by one, by name)."""
    try:
        with open(os.path.join(MODELS, "piper", model + ".onnx.json"), encoding="utf-8") as f:
            return int(json.load(f).get("num_speakers") or 1) > 1
    except (OSError, ValueError):
        return False


def voice_choices():
    """The voices to offer: Kokoro voices first (when installed), then named Piper voices whose
    model is installed (a many-reader model offers only its chosen readers), then any other
    single-voice Piper model under its own name."""
    listed = []
    try:
        from . import kokoro
        if kokoro.available():
            listed.extend(kokoro.KOKORO_VOICES.keys())
    except Exception:
        pass
    have = set(voices())
    listed += [v for v in VOICE_NAMES if not v.startswith("kokoro:") and split_name(v)[0] in have]
    named_models = {split_name(v)[0] for v in VOICE_NAMES if not v.startswith("kokoro:")}
    for v in sorted(have - named_models):
        if not _many(v):
            listed.append(v)
    return listed


def split_name(name):
    """'en_US-libritts_r-medium:42' -> ('en_US-libritts_r-medium', 42): a reader of a many-voice model."""
    base, _, sid = (name or "").partition(":")
    return base, (int(sid) if sid.isdigit() else None)


LETTER_VOICE = "en_US-norman-medium"       # says spelled letters for the British voices
_LETTER_VOICES = {}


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
            if self.espeak_voice == "en" and name.startswith("en_US"):
                # Norman's file says plain "en", which espeak-ng reads as British English: no "r" at
                # the end of R, car, star. An American voice gets American sounds.
                self.espeak_voice = "en-us"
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
            # The words go in on stdin, never as an argument: a clause starting with "-" ("-w file",
            # "--phonout=file") would be read as options, and /api/message text arrives unchecked.
            # (Plain stdin, not --stdin: that one drops the last word when there is no newline.)
            r = subprocess.run(["espeak-ng", "-q", "--ipa", "-v", self.espeak_voice],
                               input=words, capture_output=True, text=True, timeout=20)
            ph = " ".join(r.stdout.split())
            ph = re.sub(r"\([^)]+\)", "", ph)       # language-switch flags
            if words.strip() in LETTER_SOUNDS and self.espeak_voice == "en-us":
                ph = LETTER_SOUNDS[words.strip()]       # a letter alone, said as the user hears it best
            out.append(ph + (punct[:1] if punct else "") + " ")
        return list(unicodedata.normalize("NFD", "".join(out).strip()))

    def to_ids(self, phonemes):
        ids = list(self.ids["^"]) + list(self.ids["_"])
        for p in phonemes:
            if p in self.ids:
                ids += self.ids[p] + self.ids["_"]
        return ids + list(self.ids["$"])

    def synth(self, text, length_scale=None):
        """16-bit mono samples (bytes) and the sample rate. A word spelled out ('S, E, R, E, N')
        is said at half pace: see _spelled."""
        m = SPELLED.search(text)
        if m:
            return self._spelled(text, m, length_scale)
        return self._synth(text, length_scale)

    def letter_voice(self):
        """Who reads the letters of a spelled word: the LETTER_VOICE (American letter names, which the
        user prefers) unless this voice is American English itself, or that voice isn't installed or
        has another sample rate (the letters go into this voice's sentence as they are)."""
        if self.name.startswith("en_US"):
            return self
        v = _LETTER_VOICES.get(LETTER_VOICE)
        if v is None:
            try:
                v = Voice(LETTER_VOICE)
            except Exception:       # noqa: BLE001
                v = False
            _LETTER_VOICES[LETTER_VOICE] = v
        return v if v and v.session is not None and v.rate == self.rate else self

    def _spelled(self, text, m, length_scale=None):
        """A spelled word at half the old pace: the sentence up to the letters in this voice, then
        the letters read as one run by letter_voice (a run, never letters one by one: some voices,
        Norman among them, make up words when given a single letter), slowed so the letters take
        twice the time this voice used to take saying them."""
        import numpy as np
        before, after = text[:m.start()].rstrip(), text[m.end():].strip(" .")
        parts = [p.strip() for p in m.group(1).split(",")]
        run_text = "".join(". " + LETTERS.get(p, p) for p in parts) + "."
        # how long the letters took the old way (this voice, one go): the time to double
        whole, rate = self._synth(text, length_scale)
        lead, _ = self._synth(before + ".", length_scale) if before else (b"", rate)
        lead = np.frombuffer(lead, np.int16)
        lead_end = _voiced_end(lead)
        target = 2 * (len(whole) // 2 - lead_end)
        say = self.letter_voice()
        base = (length_scale or say.scales[1])
        run = np.frombuffer(say._synth(run_text, base)[0], np.int16)
        run = run[_voiced_start(run, 0):_voiced_end(run)]
        pause = int(0.3 * rate)
        if len(run):
            f = max(0.8, min(3.0, (target - pause) / len(run)))
            run = np.frombuffer(say._synth(run_text, base * f)[0], np.int16)
            run = run[_voiced_start(run, 0):_voiced_end(run) + int(0.05 * rate)]
        out = [lead[:lead_end + int(0.08 * rate)]] if before else []
        out += [np.zeros(pause, np.int16), run]
        if after:
            out.append(np.frombuffer(self._synth(after + ".", length_scale)[0], np.int16))
        return np.concatenate(out).astype(np.int16).tobytes(), rate

    def _synth(self, text, length_scale=None):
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


def _scaled_copy(path, vol):
    """A copy of a 16-bit WAV with its samples scaled by vol (for aplay, which has no volume of its
    own), beside the others in the runtime folder; the same path when vol is 1."""
    if abs(vol - 1.0) < 0.01:
        return path
    import numpy as np
    with wave.open(path, "rb") as w:
        params, frames = w.getparams(), w.readframes(w.getnframes())
    a = np.frombuffer(frames, np.int16).astype(np.float32) * vol
    out = os.path.join(_runtime(), "vol-%d.wav" % threading.get_ident())
    with wave.open(out, "wb") as w:
        w.setparams(params)
        w.writeframes(np.clip(a, -32768, 32767).astype(np.int16).tobytes())
    return out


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
                if name and name.startswith("kokoro:"):
                    from . import kokoro
                    self.voice = kokoro.KokoroVoice(name)
                else:
                    self.voice = Voice(name) if name else None
                if self.voice is not None and self.voice.session is None:
                    self.voice = None
            except Exception:       # noqa: BLE001 — a broken voice falls back to espeak-ng
                self.voice = None
        return self.voice

    def warm(self):
        threading.Thread(target=self._voice, daemon=True).start()

    def _play_file(self, path, vol=None):
        if vol is None:
            vol = max(0.0, min(1.5, float(self.settings.get("volume", store.DEFAULT_VOLUME))))
        out = self.settings.get("speaker") or ""
        if shutil.which("pw-play"):
            cmd = ["pw-play", "--volume", "%.2f" % vol] + (["--target", out] if out else []) + [path]
        elif shutil.which("paplay"):
            cmd = ["paplay", "--volume", str(int(65536 * vol))] + (["--device=" + out] if out else []) + [path]
        elif shutil.which("aplay"):             # no sound server (a Kodi box): ALSA, the volume set in a copy
            path = _scaled_copy(path, vol)
            cmd = ["aplay", "-q", "-D", out or "default", path]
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

    def play_wav(self, data):
        """Play a 16-bit WAV given as a buffer (a message from another Assistant), at the set volume.
        The scaled copy is wiped once played; with ALSA it goes through aplay's input and never
        touches the disk, elsewhere through a file in the runtime folder, removed after."""
        import struct
        import numpy as np
        from .held import wipe_bytes
        mv = memoryview(data)
        if bytes(mv[:4]) != b"RIFF" or bytes(mv[8:12]) != b"WAVE":
            return
        pos, rate, ch, pcm = 12, 16000, 1, None
        while pos + 8 <= len(mv):
            cid, size = bytes(mv[pos:pos + 4]), struct.unpack("<I", mv[pos + 4:pos + 8])[0]
            if cid == b"fmt ":
                ch, rate = struct.unpack("<HI", mv[pos + 10:pos + 16])
            elif cid == b"data":
                pcm = mv[pos + 8:pos + 8 + size]
                break
            pos += 8 + size + (size & 1)
        if pcm is None:
            return
        vol = max(0.0, min(1.5, float(self.settings.get("volume", store.DEFAULT_VOLUME))))
        a = np.frombuffer(pcm, np.int16).astype(np.float32)
        pcm.release()
        mv.release()
        a *= vol
        np.clip(a, -32768, 32767, out=a)
        out = bytearray(len(a) * 2)             # the scaled samples go straight into a wipeable buffer
        o = np.frombuffer(out, np.int16)
        o[:] = a
        del o
        a.fill(0)
        head = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + len(out), b"WAVE", b"fmt ", 16, 1, ch, rate,
                           rate * 2 * ch, 2 * ch, 16, b"data", len(out))
        try:
            if not (shutil.which("pw-play") or shutil.which("paplay")) and shutil.which("aplay"):
                dev = self.settings.get("speaker") or "default"
                with self.lock:
                    if self.cancel.is_set():
                        return
                    self.proc = proc = subprocess.Popen(["aplay", "-q", "-D", dev, "-"], stdin=subprocess.PIPE,
                                                        stderr=subprocess.DEVNULL, env=player_env())
                try:
                    proc.stdin.write(head)
                    proc.stdin.write(out)
                    proc.stdin.close()
                    proc.wait()
                except BrokenPipeError:
                    pass
                finally:
                    self.proc = None
                return
            path = os.path.join(_runtime(), "message-%d.wav" % threading.get_ident())
            with open(path, "wb") as f:
                f.write(head)
                f.write(out)
            try:
                self._play_file(path, vol=1.0)          # already scaled
            finally:
                os.remove(path)
        finally:
            wipe_bytes(out)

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
            # text on stdin, never as an argument (see Voice.phonemes)
            subprocess.run(["espeak-ng", "-v", "en-us", "-w", path], input=text, text=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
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
