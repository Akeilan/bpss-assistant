"""Spoken requests in, actions out, with no microphone or speakers: the assistant's own voice says
the requests, the listener hears them from memory, the brain acts, and the speaker is silent.
Run: python3 tests/test_roundtrip.py"""
import datetime as dt
import os
import sys
import tempfile
import time

T = tempfile.mkdtemp(prefix="asst-rt-")
os.environ["BPSS_ASSISTANT_CONFIG"] = os.path.join(T, "cfg")
os.environ["BPSS_ASSISTANT_DATA"] = os.path.join(T, "data")
sys.path.insert(0, os.path.dirname(__file__))
from test_hearing import FileEars, say16, silence  # noqa: E402
from bpss_assistant import brain, speech, store  # noqa: E402

said = []
speech.Speaker._play_file = lambda self, path: said.append(os.path.basename(path))
settings = store.Settings()
settings.update(name="Solara", heard_as=[], mic="", sensitivity=0.75, muted=False, voice="en_US-ljspeech-medium")
items = store.Items()
alerts = []
spk = speech.Speaker(settings)
spk._voice()                # loaded at start, as the app does (Speaker.warm)
b = brain.Brain(settings, items, spk, on_alert=lambda a, on: alerts.append((a.text, on)))
fails = 0


def check(c, what, got=None):
    global fails
    if not c:
        fails += 1
    print("ok  " if c else "FAIL", what, "" if got is None else repr(got))


def hear(pcm, alerting=False):
    replies = []
    e = FileEars(pcm, settings=settings, on_state=lambda s: None,
                 on_request=lambda t, d: replies.append(b.handle(t)), on_stopword=lambda w: replies.append(("STOPWORD", w)))
    e.model, e.whisper = shared
    e.alerting = alerting
    e._open()
    try:
        e._listen()
    except EOFError:
        pass
    return replies


probe = FileEars(b"", settings=settings, on_state=lambda s: None, on_request=None, on_stopword=None)
probe._load()
shared = (probe.model, probe.whisper)

r = hear(silence(0.8) + say16("Solara, set a timer for five seconds called eggs.") + silence(2.5))
check(r and r[0][0] == "Eggs timer, 5 seconds, starting now.", "spoken timer request", r)
check(len(items.of("timer")) == 1, "the timer exists")
time.sleep(5.2)
b.tick()
check(b.alert is not None and b.alert.text == "Your eggs timer is done.", "goes off", alerts)
time.sleep(0.5)
r = hear(silence(0.5) + say16("Stop.") + silence(1.5), alerting=True)
check(r and r[0][0] == "STOPWORD", "a bare 'stop' is heard while it rings", r)
b.stop_alert()
check(b.alert is None and not items.of("timer"), "stopped, and the timer is gone")
check(any(n.startswith("chime-alert") for n in said) and any(n.startswith("say-") for n in said), "it chimed and spoke", said)

r = hear(silence(0.6) + say16("Solara, remind me in twenty minutes to check the oven.") + silence(2.5))
check(r and r[0][0] == "OK, I'll remind you in 20 minutes to check the oven.", "spoken reminder", r)
r = hear(silence(0.6) + say16("Solara") + silence(1.0) + say16("what time is it?") + silence(2.5))
check(r and r[0][0].startswith("It's "), "name, a pause, then the request", r)
print("%d failed" % fails)
sys.exit(1 if fails else 0)
