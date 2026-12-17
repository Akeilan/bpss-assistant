"""The voice plays at its set volume on a desktop whose numbers use a decimal comma (found live: under
nl_NL, pw-play read "--volume 0.90" as 0 and the voice was silent). Plays a silent clip only.
Run: cd app && python3 ../tests/test_speech_locale.py"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import wave

os.environ["LC_NUMERIC"] = "nl_NL.UTF-8"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from bpss_assistant import speech  # noqa: E402

quiet = os.path.join(tempfile.mkdtemp(prefix="asst-loc-"), "quiet.wav")
with wave.open(quiet, "wb") as w:
    w.setnchannels(1), w.setsampwidth(2), w.setframerate(22050), w.writeframes(b"\0\0" * 22050 * 4)
sp = speech.Speaker({"volume": 0.9})
t = threading.Thread(target=sp._play_file, args=(quiet,))
t.start()
time.sleep(1.2)
vols = []
for o in json.loads(subprocess.run(["pw-dump"], capture_output=True, text=True).stdout):
    i = o.get("info") or {}
    if (i.get("props") or {}).get("application.name") == "pw-play" and o.get("type", "").endswith("Node"):
        vols += [p.get("volume") for p in (i.get("params") or {}).get("Props", []) if "volume" in p]
sp.stop()
t.join()
ok = any(v is not None and abs(v - 0.9) < 0.01 for v in vols)
print("ok  " if ok else "FAIL", "volume 0.9 under a decimal comma:", vols)
sys.exit(0 if ok else 1)
