"""Listening. One thread reads the microphone (parec, 16 kHz mono) and feeds the Vosk model a
grammar of nothing but the assistant's name (and, while an alert is sounding, "stop" and "snooze").
When the name is heard, what was said after it, and what follows until a pause, goes to Whisper,
and the words go to on_request. Audio lives in memory for a few seconds and is never written down.

Each assistant listens only for its own name, so two people's assistants side by side each answer
to their own name and not to the other's."""
import collections
import json
import locale
import os
import shutil
import subprocess
import threading
import time

from . import MODELS, aec

RATE = 16000
CHUNK = 1600                    # 0.1 s
SETTLE = 0.3                    # s after the music is confirmed paused, for the speakers' own delay (a margin, not measured)
FRAME = 480                     # 30 ms, for the loudness check
DEBUG = bool(os.environ.get("BPSS_ASSISTANT_DEBUG"))


def log(*a):
    """With BPSS_ASSISTANT_DEBUG=1: what it's doing, as text on stderr (never any audio)."""
    if DEBUG:
        import sys
        print(time.strftime("%H:%M:%S"), *a, file=sys.stderr, flush=True)


STOPWORDS = ["stop", "snooze", "okay stop", "stop it", "dismiss"]


def sources():
    """Microphones PipeWire knows: [(name, description)], monitors left out. Without PipeWire
    (a Kodi box), the ALSA capture devices."""
    if not shutil.which("pactl"):
        return alsa_devices("arecord")
    try:
        out = subprocess.run(["pactl", "-f", "json", "list", "sources"], capture_output=True, text=True, timeout=5).stdout
        return [(s["name"], s.get("description") or s["name"]) for s in json.loads(out)
                if not s["name"].endswith(".monitor") and s.get("monitor_of_sink") in (None, "", "n/a")
                and not s["name"].startswith(aec.PREFIX)]
    except Exception:       # noqa: BLE001
        try:
            out = subprocess.run(["pactl", "list", "short", "sources"], capture_output=True, text=True, timeout=5).stdout
            return [(l.split("\t")[1], l.split("\t")[1]) for l in out.splitlines()
                    if ".monitor" not in l and aec.PREFIX not in l]
        except Exception:   # noqa: BLE001
            return []


def load_whisper():
    """Whisper base.en. Installed, its weights come in two halves (model.bin.1, model.bin.2: no
    file in the package source may pass 100 MB), joined here in memory."""
    from faster_whisper import WhisperModel
    d = os.path.join(MODELS, "whisper-base.en")
    threads = max(2, min(6, (os.cpu_count() or 4) - 2))
    if os.path.exists(os.path.join(d, "model.bin")):
        return WhisperModel(d, device="cpu", compute_type="int8", cpu_threads=threads)
    files = {}
    for f in os.listdir(d):
        if not f.startswith("model.bin."):
            with open(os.path.join(d, f), "rb") as fh:
                files[f] = fh.read()
    parts = sorted((f for f in os.listdir(d) if f.startswith("model.bin.")), key=lambda f: int(f.rsplit(".", 1)[1]))
    if not parts:
        raise FileNotFoundError("the Whisper model isn't installed (bpss-assistant-whisper-1 and -2)")
    blob = bytearray()
    for f in parts:
        with open(os.path.join(d, f), "rb") as fh:
            blob += fh.read()
    files["model.bin"] = bytes(blob)
    del blob
    return WhisperModel("whisper-base.en", device="cpu", compute_type="int8", cpu_threads=threads, files=files)


def alsa_devices(tool):
    """[(ALSA name, description)] from `aplay -L` / `arecord -L`: the sound cards' own devices
    (plughw: converts rate and channels), and default."""
    try:
        out = subprocess.run([tool, "-L"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    found, name = [], None
    for line in out.splitlines():
        if line and not line[0].isspace():
            name = line.strip()
        elif name and line.strip():
            if name == "default" or name.startswith("plughw:"):
                found.append((name, "%s (%s)" % (line.strip(), name)))
            name = None
    return found


def sinks():
    """Speakers and headphones PipeWire knows: [(name, description)]. Without PipeWire (a Kodi
    box), the ALSA playback devices."""
    if not shutil.which("pactl"):
        return alsa_devices("aplay")
    try:
        out = subprocess.run(["pactl", "-f", "json", "list", "sinks"], capture_output=True, text=True, timeout=5).stdout
        return [(s["name"], s.get("description") or s["name"]) for s in json.loads(out)]
    except Exception:       # noqa: BLE001
        return []


def _span(ring, t0, t1):
    """The audio between t0 and t1 seconds (of the recogniser's stream) from the ring buffer."""
    a, b = int(max(0.0, t0) * RATE), int(t1 * RATE)
    out = bytearray()
    for s, p in ring:
        n = len(p) // 2
        lo, hi = max(a, s), min(b, s + n)
        if lo < hi:
            out += p[(lo - s) * 2:(hi - s) * 2]
    return bytes(out)


def _key(word):
    """A rough sound-key: Jeeves, Geeves, Cheeves, Jeeve's all come out alike."""
    import re
    w = re.sub(r"[^a-z]", "", word.lower())
    for a, b in (("ph", "f"), ("ch", "j"), ("sh", "s"), ("ck", "k"), ("q", "k"), ("x", "ks"),
                 ("ge", "je"), ("gi", "ji"), ("gy", "jy"), ("c", "k"), ("z", "s"), ("v", "f"),
                 ("y", "i"), ("ee", "i"), ("ea", "i"), ("ie", "i"), ("oo", "u"), ("ou", "u")):
        w = w.replace(a, b)
    return re.sub(r"(.)\1+", r"\1", w)


def sounds_like(text, names):
    """Whether text holds a word (or run of words) that sounds like one of the names."""
    import difflib
    import re
    heard = re.findall(r"[a-z']+", (text or "").lower())
    for name in names:
        want = _key(name.replace(" ", ""))
        n = len(name.split())
        for i in range(len(heard)):
            for j in (n, n + 1):
                got = _key("".join(heard[i:i + j]))
                if got and difflib.SequenceMatcher(None, want, got).ratio() >= 0.7:
                    return True
    return False


def rms(pcm):
    import numpy as np
    a = np.frombuffer(pcm, np.int16).astype(np.float32)
    return float(np.sqrt(np.mean(a * a))) if len(a) else 0.0


class Ears(threading.Thread):
    """state: 'off' (muted or no mic), 'wake' (listening for the name), 'command' (taking the request),
    'thinking'. Callbacks run on this thread: the app moves them to the main loop."""

    name_start = 0.0
    near_miss = 0.0

    def __init__(self, settings, on_state, on_request, on_stopword, on_level=None):
        super().__init__(daemon=True, name="ears")
        self.settings = settings
        self.on_state = on_state
        self.on_request = on_request
        self.on_stopword = on_stopword
        self.on_level = on_level
        self.alerting = False
        self.speaking = False
        self.quit = False
        self.restart = threading.Event()
        self.state = None
        self.proc = None
        self.model = None
        self.whisper = None
        self.error = None
        self.floor = 200.0
        self.teach = None           # a list collecting free-form hearings while the name is taught
        self.listen_now = False     # take a request without the name (after it asked a question)
        self.last_audio = None      # the request being answered (held.Held): a message is cut from it
        self.hint_names = None      # set by the app: names messages go to, for Whisper's hint
        self.deaf_until = 0.0       # its own name is ignored until then (relay.py: a message it sent is playing)
        self.aec = aec.EchoCancel(log)  # the mic with this machine's own sound taken out

    # ---- models
    def _load(self):
        from vosk import Model, SetLogLevel
        SetLogLevel(-1)
        if self.model is None:
            self.model = Model(os.path.join(MODELS, "vosk-model-small-en-us-0.15"))
        if self.whisper is None:
            self.whisper = load_whisper()

    def names(self):
        """The phrases that wake it: the name, and how the model was taught to hear it."""
        n = (self.settings.get("name") or "").strip().lower()
        out = [n] if n else []
        out += [h.lower() for h in self.settings.get("heard_as") or [] if h and h.lower() not in out]
        return out

    def _recogniser(self):
        from vosk import KaldiRecognizer
        # Vosk writes its results with the C library's number format: under a locale with a decimal
        # comma (nl_NL, de_DE...) "0.95" becomes "0,95" and the JSON breaks. GTK sets the desktop's
        # locale at start, so numbers are put back to C here, each time.
        locale.setlocale(locale.LC_NUMERIC, "C")
        if self.teach is not None:
            r = KaldiRecognizer(self.model, RATE)
        else:
            words = list(self.names())
            if self.alerting:
                words += STOPWORDS
            r = KaldiRecognizer(self.model, RATE, json.dumps(words + ["[unk]"]))
        r.SetWords(True)
        return r

    # ---- the microphone
    def _open(self):
        mic = self.settings.get("mic") or ""
        if shutil.which("parec"):
            cmd = ["parec", "--rate=%d" % RATE, "--channels=1", "--format=s16le", "--raw", "--latency-msec=100",
                   "--client-name=BPSS Assistant", "--stream-name=Listening"]
            src = None
            if self.settings.get("echo_cancel", True) and not os.environ.get("BPSS_ASSISTANT_NO_AEC"):
                src = self.aec.start(mic, self.settings.get("speaker") or "")
            if src or mic:
                cmd.insert(1, "--device=" + (src or mic))
        elif shutil.which("pw-record"):
            cmd = ["pw-record", "--rate", str(RATE), "--channels", "1", "--format", "s16", "-"]
            if mic:
                cmd[1:1] = ["--target", mic]
        else:                                   # no sound server (a Kodi box): ALSA itself
            cmd = ["arecord", "-q", "-D", mic or "default", "-r", str(RATE), "-c", "1", "-f", "S16_LE", "-t", "raw"]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)

    def _close(self):
        self.aec.stop()
        p, self.proc = self.proc, None
        if p is not None:
            try:
                p.terminate()
                p.wait(timeout=2)
            except Exception:       # noqa: BLE001
                pass

    def _read(self, n=CHUNK * 2):
        buf = b""
        while len(buf) < n:
            got = self.proc.stdout.read(n - len(buf)) if self.proc else b""
            if not got:
                raise EOFError("the microphone stopped")
            buf += got
        return buf

    def _drain(self, settle):
        """Throw away the audio waiting in the pipe, then settle more seconds of it. Bytes dropped."""
        n = 0
        if self.proc is not None and self.proc.stdout is not None:
            fd = self.proc.stdout.fileno()
            os.set_blocking(fd, False)
            try:
                while True:
                    got = os.read(fd, 65536)        # the mic pipe is unbuffered: read it directly
                    if not got:
                        break
                    n += len(got)
            except BlockingIOError:
                pass
            finally:
                os.set_blocking(fd, True)
        for _ in range(int(round(settle * RATE / CHUNK))):
            n += len(self._read())
        return n

    def _set(self, state):
        if state != self.state:
            log("state", self.state, "->", state)
            self.state = state
            self.on_state(state)

    # ---- the loop
    def run(self):
        try:
            self._load()
        except Exception as e:      # noqa: BLE001
            self.error = "The speech models couldn't load: %s" % e
            self._set("off")
            return
        while not self.quit:
            if self.settings.get("muted") or not self.names() and self.teach is None:
                self._set("off")
                self.restart.wait(1.0)
                self.restart.clear()
                continue
            try:
                self._open()
                self.error = None
                self._listen()
            except EOFError:
                self.error = "The microphone isn't answering. Is it plugged in?"
                self._set("off")
                time.sleep(3)
            except Exception as e:      # noqa: BLE001
                import traceback
                traceback.print_exc()
                self.error = str(e)
                self._set("off")
                time.sleep(3)
            finally:
                self._close()

    def _listen(self):
        rec, fed = self._recogniser(), 0
        ring = collections.deque(maxlen=int(14 * RATE / CHUNK))      # (first sample, pcm)
        alerting, names = self.alerting, self.names()
        log("listening for", names, "on", self.settings.get("mic") or "the default mic")
        self._set("wake")
        lv_sum, lv_n = 0.0, 0
        while not self.quit:
            if self.restart.is_set() or self.settings.get("muted"):
                self.restart.clear()
                return
            if alerting != self.alerting or names != self.names():
                alerting, names = self.alerting, self.names()
                rec, fed = self._recogniser(), 0
                ring.clear()
            if self.listen_now and not self.speaking:
                self.listen_now = False
                self._command(b"")
                rec, fed = self._recogniser(), 0
                ring.clear()
                if self.state != "off":
                    self._set("wake")
                continue
            pcm = self._read()
            level = rms(pcm)
            if self.on_level:
                self.on_level(level)
            if self.speaking and not self.alerting:
                rec, fed = self._recogniser(), 0                 # its own voice isn't a request
                ring.clear()
                continue
            lv_sum, lv_n = lv_sum + level, lv_n + 1
            if lv_n >= 50:
                log("level avg %.0f, room floor %.0f" % (lv_sum / lv_n, self.floor))
                lv_sum, lv_n = 0.0, 0
            ring.append((fed, pcm))
            if self.state == "wake" and level < self.floor * 2.5:
                self.floor = 0.97 * self.floor + 0.03 * max(level, 30.0)
            fed += len(pcm) // 2
            if not rec.AcceptWaveform(pcm):
                continue
            res = json.loads(rec.Result())
            if res.get("text"):
                log("vosk heard", repr(res["text"]), [(w.get("word"), round(w.get("conf", 0), 2)) for w in res.get("result") or []])
            if self.teach is not None:
                if res.get("text"):
                    self.teach.append(res["text"])
                continue
            hit = self._match(res.get("result") or [], names, alerting)
            if not hit:
                continue
            kind, end = hit
            if kind == "name" and time.time() < self.deaf_until:
                # a message it just sent is playing on another Assistant nearby, with this name in
                # it: not a call for this one
                log("name ignored: a message it sent is playing elsewhere (%.1fs left)" % (self.deaf_until - time.time()))
                rec, fed = self._recogniser(), 0
                ring.clear()
                continue
            if kind == "stop":
                self.on_stopword(res.get("text", "stop"))
                rec, fed = self._recogniser(), 0
                ring.clear()
                continue
            if not self._confirm(_span(ring, self.name_start - 0.25, end + 0.6), names):
                rec, fed = self._recogniser(), 0                 # a squeal, a bark, the telly: not the name
                ring.clear()
                continue
            after = b"".join(p[max(0, int(end * RATE) - s) * 2:] for s, p in ring if s + len(p) // 2 > end * RATE)
            self._command(after)
            rec, fed = self._recogniser(), 0
            ring.clear()
            if self.state != "off":
                self._set("wake")

    def _match(self, result, names, alerting):
        """('name', end in seconds) when the result holds the name, ('stop', 0) for a stop word."""
        sens = float(self.settings.get("sensitivity", 0.75))
        words = [(w.get("word", ""), float(w.get("conf", 0)), float(w.get("end", 0)), float(w.get("start", 0)))
                 for w in result]
        seq = [w[0] for w in words]
        for phrase in names:
            p = phrase.split()
            for i in range(len(seq) - len(p) + 1):
                if seq[i:i + len(p)] == p and min(w[1] for w in words[i:i + len(p)]) >= sens:
                    self.name_start = words[i][3]
                    return "name", words[i + len(p) - 1][2]
        if alerting:
            for w, c, _e, _s in words:
                if w in ("stop", "snooze", "dismiss", "okay") and c >= 0.6:
                    return "stop", 0
        return None

    def _confirm(self, pcm, names):
        """Vosk only listens for the name, so any loud name-shaped sound (a child squealing, a dog)
        comes out as the name, even at full confidence. Whisper listens to the same moment freely:
        the wake stands only if it heard something that sounds like the name."""
        if self.teach is not None or not pcm or self.whisper is None:
            return True
        t0 = time.time()
        try:
            import numpy as np
            a = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768.0
            # told the name, Whisper spells it right; squeals and barks still come back as no speech
            prompt = ", ".join(n.title() for n in names) + "."
            segs, _info = self.whisper.transcribe(a, language="en", beam_size=1, vad_filter=False,
                                                  condition_on_previous_text=False, without_timestamps=True,
                                                  initial_prompt=prompt)
            text = " ".join(s.text for s in segs).strip()
        except Exception as e:      # noqa: BLE001 — never lose a real wake to a fault here
            log("name check failed: %s" % e)
            return True
        ok = sounds_like(text, names + list(self.settings.get("heard_as") or []))
        why = "wake"
        if not ok and text and time.time() - self.near_miss < 8.0:
            ok, why = True, "wake (said again)"         # a person calling twice; noise never gets here
        elif not ok:
            why = "ignored"
            if text:
                self.near_miss = time.time()
        log("name check: whisper heard %r in %.2fs -> %s" % (text, time.time() - t0, why))
        if ok:
            self.near_miss = 0.0
        return ok

    def _voiced(self, pcm):
        """Seconds of speech in pcm, by loudness above the room's quiet."""
        n = 0
        thr = max(self.floor * 3.0, 350.0)
        for i in range(0, len(pcm) - FRAME * 2 + 1, FRAME * 2):
            if rms(pcm[i:i + FRAME * 2]) > thr:
                n += 1
        return n * FRAME / RATE

    def _command(self, said):
        """The request: what came after the name, then listen on until a pause.

        When music was playing, hearing the name pauses it and waits until the page confirms it has
        stopped (on_state, before this goes on). Everything recorded until then is the song, so it is
        left out (or Whisper writes down the lyrics), along with a moment for the speakers to fall
        quiet; then the chime says go on, and the request is what follows."""
        self.music_was_on = False
        self._set("command")
        if self.music_was_on:
            dropped = len(said) + self._drain(SETTLE)
            log("music paused: %.2fs of it left out" % (dropped / 2 / RATE))
            said = b""
        heard_more = self._voiced(said) >= 0.35
        log("name heard; %.2fs of audio after it, %.2fs voiced, floor %.0f" % (len(said) / 2 / RATE, self._voiced(said), self.floor))
        if not heard_more:
            self.on_state("prompt")         # it chimes: go on
        audio, quiet, spoke, t0 = bytearray(said), 0.0, heard_more, time.time()
        thr = max(self.floor * 3.0, 350.0)
        tail = 0.0 if heard_more else 0.0
        while time.time() - t0 < 15.0:         # long enough for a message to another Assistant
            # a request said in one breath with the name has usually ended: a short wait for more
            if spoke and quiet >= (0.8 if heard_more else 1.0):
                break
            if not spoke and time.time() - t0 > 5.0:
                break
            pcm = self._read()
            if self.on_level:
                self.on_level(rms(pcm))
            audio += pcm
            loud = any(rms(pcm[i:i + FRAME * 2]) > thr for i in range(0, len(pcm) - FRAME * 2 + 1, FRAME * 2))
            if loud:
                spoke, quiet = True, 0.0
            else:
                quiet += CHUNK / RATE
            tail += CHUNK / RATE
        log("request ended: spoke=%s quiet=%.1fs length=%.1fs thr=%.0f" % (spoke, quiet, len(audio) / 2 / RATE, thr))
        if not spoke:
            self.on_request("", 0.0)
            return
        self._set("thinking")
        t0 = time.time()
        text = self.transcribe(bytes(audio))
        log("whisper heard %r in %.1fs" % (text, time.time() - t0))
        from .held import Held
        held = self.last_audio = Held(audio, "the request's audio")     # the same buffer, not a copy
        try:
            self.on_request(text, len(audio) / 2 / RATE)
        finally:
            self.last_audio = None
            if held.timer is None:              # not a message: wiped now, not 15 s on
                held.wipe()

    def transcribe(self, pcm):
        import numpy as np
        a = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768.0
        segs, _info = self.whisper.transcribe(
            a, language="en", beam_size=5, vad_filter=False, condition_on_previous_text=False,
            initial_prompt=self.prompt())
        return " ".join(s.text.strip() for s in segs).strip()

    def prompt(self):
        """Whisper's hint: what requests look like, and the names messages go to."""
        p = ("Set a timer for 10 minutes. Remind me at 7 pm to take the bins out. Play a song. "
             "Tell everyone dinner is ready. Announce everywhere, time for bed.")
        try:
            names = [n for n in (self.hint_names() if self.hint_names else []) if n.lower() not in ("everyone", "everywhere")]
        except Exception:       # noqa: BLE001
            names = []
        if names:
            p += " Messages for: %s." % ", ".join(names[:24])
        return p

    def words(self, pcm):
        """Whisper's words with their times in the recording: [(word, start s, end s)]."""
        import numpy as np
        a = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768.0
        segs, _info = self.whisper.transcribe(a, language="en", beam_size=5, vad_filter=False,
                                              condition_on_previous_text=False, word_timestamps=True)
        return [(w.word.strip(), w.start, w.end) for s in segs for w in (s.words or [])]

    def stop(self):
        self.quit = True
        self.restart.set()
        self._close()
