"""The hearing path without a microphone: the assistant's own voice says requests, with silence
around them, and the listener is fed that audio in place of the mic.
Run with the project's Python: third_party/venv/bin/python tests/test_hearing.py"""
import io
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from bpss_assistant import hearing, speech  # noqa: E402

import numpy as np  # noqa: E402

voice = speech.Voice("en_US-ljspeech-medium")


def say16(text):
    pcm, rate = voice.synth(text)
    a = np.frombuffer(pcm, np.int16).astype(np.float32)
    b = np.interp(np.arange(0, len(a), rate / 16000), np.arange(len(a)), a) * 0.5   # a little quieter
    return b.astype(np.int16).tobytes()


def silence(s):
    rng = np.random.default_rng(1)
    return (rng.normal(0, 60, int(16000 * s))).astype(np.int16).tobytes()     # a quiet room


class FileEars(hearing.Ears):
    def __init__(self, pcm, **kw):
        super().__init__(**kw)
        self.src = io.BytesIO(pcm)

    def _open(self):
        self.proc = self

    @property
    def stdout(self):
        return self.src

    def _close(self):
        pass


def main():
    global FileEars
    # a desktop whose numbers use a decimal comma, as GTK sets it (the bug found in the live test)
    import locale
    for loc in ("nl_NL.UTF-8", "de_DE.UTF-8"):
        try:
            locale.setlocale(locale.LC_ALL, "")
            locale.setlocale(locale.LC_NUMERIC, loc)
            print("numbers as", loc)
            break
        except locale.Error:
            continue
    cases = [
        ("Solara, set a timer for ten minutes called pasta.", "solara", True),
        ("Solara, remind me at seven p m to take the bins out.", "solara", True),
        ("Jarvis, play Blue Train by John Coltrane.", "jarvis", True),
        ("Solara, what time is it?", "jarvis", False),        # someone else's assistant name: no answer
        ("I put the pasta on for ten minutes.", "solara", False),
    ]
    fails = 0
    for text, name, should in cases:
        got = []
        st = []
        pcm = silence(1.0) + say16(text) + silence(2.5)
        settings = {"name": name, "heard_as": [], "mic": "", "sensitivity": 0.75, "muted": False}
        e = FileEars(pcm, settings=settings, on_state=st.append, on_request=lambda t, d: got.append(t),
                     on_stopword=lambda w: None)
        if not hasattr(FileEars, "_models"):
            e._load()
            FileEars._models = (e.model, e.whisper)
        e.model, e.whisper = FileEars._models
        t0 = time.time()
        try:
            e._open()
            e._listen()
        except EOFError:
            pass
        ok = bool(got and got[0]) == should
        fails += not ok
        print("%s  name=%-7s %r\n      -> %r  (%.1fs, states %s)" % ("ok  " if ok else "FAIL", name, text, got, time.time() - t0, st))
    print("%d cases, %d failed" % (len(cases), fails))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
