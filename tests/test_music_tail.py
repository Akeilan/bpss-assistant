"""When the name pauses the music, everything recorded until the pause is confirmed (and a moment
after, for the speakers) is left out of the request. Run: python3 tests/test_music_tail.py"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
import numpy as np  # noqa: E402
from bpss_assistant import hearing as H  # noqa: E402

fails = []


def tone(secs, amp):
    t = np.arange(int(H.RATE * secs)) / H.RATE
    return (amp * np.sin(2 * np.pi * 220 * t)).astype(np.int16).tobytes()


def run(music_on, said):
    e = H.Ears.__new__(H.Ears)
    e.state, e.floor, e.on_level, e.proc = "wake", 300.0, None, None
    got = {}
    e.on_state = lambda s: setattr(e, "music_was_on", music_on) if s == "command" else None
    voice = [tone(H.CHUNK / H.RATE, 3000)] * 6
    e._read = lambda: voice.pop(0) if voice else tone(H.CHUNK / H.RATE, 0)
    e.transcribe = lambda pcm: got.setdefault("pcm", pcm) and "x"
    e.on_request = lambda text, secs: None
    e._command(said)
    return got.get("pcm", b"")


def check(c, what):
    print("ok  " if c else "FAIL", what)
    if not c:
        fails.append(what)


song = tone(0.8, 2000)                # the song, still playing until the pause lands
a = run(True, song)
b = run(False, song)
check(song not in a, "music on: the song after the name is left out")
check(b.startswith(song), "no music: what followed the name is kept")
e = H.Ears.__new__(H.Ears)
e.proc = None
reads = []
e._read = lambda: reads.append(1) or tone(H.CHUNK / H.RATE, 0)
e._drain(H.SETTLE)
check(len(reads) * H.CHUNK / H.RATE == H.SETTLE, "music on: %.1f s more is let go by for the speakers" % H.SETTLE)
# with a real unbuffered pipe, like the microphone's: what's waiting is thrown away, without blocking
import subprocess  # noqa: E402
e = H.Ears.__new__(H.Ears)
e.proc = subprocess.Popen(["sh", "-c", "head -c 48000 /dev/zero; sleep 5"], stdout=subprocess.PIPE, bufsize=0)
time.sleep(0.5)
t0 = time.time()
dropped = e._drain(0)
check(dropped == 48000 and time.time() - t0 < 0.5, "the waiting audio in the mic pipe is thrown away (%d bytes)" % dropped)
e.proc.kill()
print("%d failed" % len(fails))
sys.exit(1 if fails else 0)
