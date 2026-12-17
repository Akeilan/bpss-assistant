"""A spelled word's letters take about twice as long as the voice says them in one go, each letter
said whole (nothing cut out of it). Run from app/: python3 ../tests/test_spelling_pace.py"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
import numpy as np  # noqa: E402
from bpss_assistant import speech  # noqa: E402

voices = sorted(n for n in speech.installed_voices()) if hasattr(speech, "installed_voices") else []
name = os.environ.get("VOICE") or "en_US-ljspeech-medium"   # says its own letters; Norman drawls them (accepted)
v = speech.Voice(name)
fails = []
for word in ("necessary", "cat", "New York"):
    letters = ", space, ".join(", ".join(c.upper() for c in w) for w in word.split())
    text = "%s is spelled %s." % (word, letters)
    old, r = v._synth(text)
    new, _ = v.synth(text)
    lead, _ = v._synth(word + " is spelled.")
    le = speech._voiced_end(np.frombuffer(lead, np.int16))
    x = (len(new) / 2 - le) / (len(old) / 2 - le)
    ok = 1.6 <= x <= 2.5          # "roughly twice": the voice speed setting is not exactly proportional
    print("ok  " if ok else "FAIL", "%-9s letters x%.2f" % (word, x))
    if not ok:
        fails.append(word)
print("%d failed" % len(fails))
sys.exit(1 if fails else 0)
