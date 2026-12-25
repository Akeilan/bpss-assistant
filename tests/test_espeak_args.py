"""SR-07: text to be spoken never reaches espeak-ng as an argument, so a message that starts with "-"
("-w file", "--phonout=file") is said, not taken as options that write files. Plays nothing: the
player is stubbed out, and espeak-ng runs only with -q or -w into a WAV this test owns.
Run from app/: python3 ../tests/test_espeak_args.py"""
import os
import random
import shutil
import string
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from bpss_assistant import speech  # noqa: E402

fails = []

# A folder named in letters only: digits and dots would be rewritten or split by the clause rules.
tmp = os.path.join(tempfile.gettempdir(), "asstsr" + "".join(random.choice(string.ascii_lowercase) for _ in range(10)))
os.makedirs(tmp)
os.environ["XDG_RUNTIME_DIR"] = tmp             # say()'s own WAV lands here too
target = os.path.join(tmp, "victim")
existing = os.path.join(tmp, "keep")
# getopt takes "-wFILE" whole. The first five are options when passed as an argument; the rest are
# other spellings a message could use.
ATTACKS = ["-w" + target, "--phonout=" + target, "-f" + existing, "--phonout=" + existing,
           "-w" + existing, "-w " + target, "-- -w" + target, "hello -w" + target]


def fresh():
    if os.path.exists(target):
        os.remove(target)
    with open(existing, "w") as f:
        f.write("untouched")


def unharmed(where, text):
    if os.path.exists(target):
        fails.append("%s: %r created %s" % (where, text, target))
    with open(existing) as f:
        if f.read() != "untouched":
            fails.append("%s: %r changed %s" % (where, text, existing))


def bare_voice():
    v = object.__new__(speech.Voice)            # phonemes() needs only the espeak voice
    v.espeak_voice = "en-us"
    return v


# 1. Argument lists, with subprocess.run stubbed: the text is on stdin and nowhere in argv.
calls = []
real_run = subprocess.run


def fake_run(cmd, *a, **kw):
    calls.append((list(cmd), kw.get("input")))
    return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")


speech.subprocess.run = fake_run
try:
    for text in ATTACKS:
        calls.clear()
        bare_voice().phonemes(text)
        for cmd, inp in calls:
            if any(arg not in ("espeak-ng", "-q", "--ipa", "-v", "en-us") for arg in cmd):
                fails.append("phonemes argv has text: %r" % cmd)
            if not inp:
                fails.append("phonemes sent nothing on stdin for %r" % text)
        sp = speech.Speaker({"voice": ""})
        sp._play_file = lambda *a, **k: None
        calls.clear()
        if shutil.which("espeak-ng"):
            sp.say(text)
            if len(calls) != 1 or calls[0][1] != text or text in calls[0][0] or calls[0][0][-2] != "-w":
                fails.append("say: argv %r stdin %r" % calls[0] if calls else "say: espeak-ng not run")
finally:
    speech.subprocess.run = real_run

# 2. The real espeak-ng: each payload is live as an argument, and harmless the way the app passes it.
if shutil.which("espeak-ng"):
    for text in ATTACKS[:5]:
        clause = speech.CLAUSE.findall(speech.spoken_numbers(speech.spoken_letters(text)))[0][0]
        fresh()
        # "-w" sends the sound to that file; anything else gets -q so the control is silent too
        quiet = [] if clause.startswith("-w") else ["-q"]
        real_run(["espeak-ng"] + quiet + ["-v", "en-us", clause], stdin=subprocess.DEVNULL,
                 capture_output=True, timeout=20)
        live = os.path.exists(target) or open(existing).read() != "untouched"
        # "--phonout" writes even with nothing to say; "-wFILE" alone (no text left) makes no WAV on
        # espeak-ng 1.51, so for "-w"/"-f" only part 1 (nothing in argv) proves the fix.
        if not live and text.startswith("--phonout"):
            fails.append("control: %r did nothing even as an argument (test payload is dead)" % clause)
    for text in ATTACKS:
        fresh()
        ph = bare_voice().phonemes(text)
        unharmed("phonemes", text)
        if not ph:
            fails.append("phonemes: nothing said for %r" % text)
        fresh()
        sp = speech.Speaker({"voice": ""})
        played = []
        sp._play_file = lambda path, vol=None: played.append(os.path.getsize(path) if os.path.exists(path) else 0)
        sp.say(text)
        unharmed("say", text)
        if not played or played[0] < 1000:
            fails.append("say: no speech made for %r" % text)
else:
    print("espeak-ng not installed: real-program part skipped")

shutil.rmtree(tmp, ignore_errors=True)
print("FAIL\n  " + "\n  ".join(fails) if fails else "OK: no clause reaches espeak-ng as an option")
sys.exit(1 if fails else 0)
