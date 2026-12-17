"""Whisper's check of the name before Jeeves wakes (found live: a child squealing at the dog woke it,
Vosk sure at confidence 1.0). Names said aloud pass; squeals, barks, noise and other words do not.
Run: cd app && python3 ../tests/test_namecheck.py"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from bpss_assistant import hearing, speech  # noqa: E402

R = 16000
rng = np.random.default_rng(1)
ears = hearing.Ears.__new__(hearing.Ears)
ears.teach, ears.settings, ears.whisper = None, {"heard_as": []}, hearing.load_whisper()


def voice(name, text, speaker=None):
    v = speech.Voice(name)
    if speaker is not None:
        v.speaker = speaker
    pcm, rate = v.synth(text)
    a = np.frombuffer(pcm, np.int16).astype(np.float32)
    a = np.interp(np.arange(0, len(a), rate / R), np.arange(len(a)), a)
    return np.concatenate([np.zeros(4000), a[:int(1.4 * R)], np.zeros(4000)])


def squeal(base, wob, dur=1.2):
    t = np.arange(int(dur * R)) / R
    f = base + wob * np.sin(2 * np.pi * 6 * t) + 300 * np.sin(2 * np.pi * 0.9 * t)
    return np.sin(2 * np.pi * np.cumsum(f) / R) * np.hanning(len(t)) ** 0.3 * 12000


def bark():
    t = np.arange(int(0.25 * R)) / R
    b = (np.sin(2 * np.pi * 450 * t * (1 - t)) + 0.6 * rng.standard_normal(len(t))) * np.exp(-t * 14) * 15000
    return np.concatenate([np.zeros(3000), b, np.zeros(2500), b * 0.8, np.zeros(3000)])


cases = [("Jeeves, what time is it? (Norman)", voice("en_US-norman-medium", "Jeeves, what time is it?"), True),
         ("Jeeves. (Linda)", voice("en_US-ljspeech-medium", "Jeeves."), True),
         ("Jeeves, set a timer (Linda)", voice("en_US-ljspeech-medium", "Jeeves, set a timer."), True),
         ("Jeeves. (LibriTTS reader 14)", voice("en_US-libritts_r-medium", "Jeeves.", 14), True),
         ("squeal 1.2 kHz", squeal(1200, 400), False), ("squeal 1.8 kHz", squeal(1800, 600), False),
         ("squeal 2.6 kHz", squeal(2600, 500, 0.7), False), ("bark", bark(), False),
         ("noise", rng.standard_normal(int(0.8 * R)) * 6000, False),
         ("Cheese!", voice("en_US-ljspeech-medium", "Cheese!"), False),
         ("Hey Steve!", voice("en_US-norman-medium", "Hey Steve!"), False),
         ("Good boy!", voice("en_US-ljspeech-medium", "Good boy!"), False)]
bad = 0
for label, a, want in cases:
    ears.near_miss = 0.0
    got = ears._confirm(a.astype(np.int16).tobytes(), ["jeeves"])
    bad += got != want
    print("ok  " if got == want else "FAIL", "%-36s %s" % (label, "wakes" if got else "ignored"))
# calling twice gets through, a second squeal does not
ears.near_miss = 0.0
first = ears._confirm(voice("en_US-norman-medium", "Jeeves.").astype(np.int16).tobytes(), ["jeeves"])
again = ears._confirm(voice("en_US-norman-medium", "Jeeves.").astype(np.int16).tobytes(), ["jeeves"])
ok = first or again
bad += not ok
print("ok  " if ok else "FAIL", "Jeeves. (Norman) twice              %s" % ("wakes" if ok else "ignored"))
ears.near_miss = 0.0
s2 = ears._confirm(squeal(1800, 600).astype(np.int16).tobytes(), ["jeeves"]) or \
    ears._confirm(squeal(1800, 600).astype(np.int16).tobytes(), ["jeeves"])
bad += s2
print("ok  " if not s2 else "FAIL", "squeal twice                        %s" % ("wakes" if s2 else "ignored"))
for t, want in (("Geeves", True), ("Jeeve's", True), ("(screaming)", False), ("Yes!", False), ("Steve", False)):
    got = hearing.sounds_like(t, ["jeeves"])
    bad += got != want
    print("ok  " if got == want else "FAIL", "sounds like Jeeves: %-16r %s" % (t, got))
print("%d failed" % bad)
sys.exit(1 if bad else 0)
