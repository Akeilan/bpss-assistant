"""Message audio is wiped 15 seconds after the machine is done with it (held.py), on the sender
(after sending) and the receiver (after playing): the buffer is zeroed and emptied when the timer
runs out, not before; a plain request's audio is wiped at once. Takes about 16 s (the real timer).
Run: python3 tests/test_held.py"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from bpss_assistant import held  # noqa: E402

fails = 0


def check(what, ok, val=""):
    global fails
    fails += not ok
    print("%s  %s %s" % ("ok  " if ok else "FAIL", what, val))


check("the rule is 15 seconds", held.KEEP_AFTER_USE == 15.0)
buf = bytearray(b"\x01\x02" * 8000)
h = held.Held(buf)
check("same buffer, no copy", h.buf is buf)
time.sleep(1.0)
check("kept while in use", len(h) == 16000 and not h.wiped)
t0 = time.monotonic()
h.done()
time.sleep(14.5)
check("still there at 14.5 s after use", len(h) == 16000 and not h.wiped, "%.1fs" % (time.monotonic() - t0))
time.sleep(1.0)
check("wiped by 15.5 s after use", h.wiped and len(h.buf) == 0, "%.1fs" % (time.monotonic() - t0))
check("the caller's buffer is empty too", len(buf) == 0)

b2 = bytearray(b"\x07" * 100)
v = memoryview(b2)              # something still looking at it: zeros, even if it can't be emptied
h2 = held.Held(b2)
h2.wipe()
check("zeroed though still looked at", not any(v), "")
v.release()

b3 = bytearray(b"\x05" * 10)
held.wipe_bytes(b3)
check("a used copy is emptied", len(b3) == 0)
print("%d failed" % fails)
sys.exit(1 if fails else 0)
