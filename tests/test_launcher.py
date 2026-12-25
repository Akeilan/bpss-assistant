"""The launcher (/usr/bin/bpss-assistant) never takes a module from the folder it's started in: a
copy of it, pointed at a stand-in install in a throwaway folder, is started from a folder holding a
planted bpss_assistant package and a planted json.py, and the installed one runs, with the real
json. The Kodi box's image starts it the same way (pi/Dockerfile). Nothing real is started.
Run: python3 tests/test_launcher.py"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LAUNCHER = os.path.join(ROOT, "packaging", "root", "usr", "bin", "bpss-assistant")

fails = 0


def check(what, ok, val=""):
    global fails
    fails += not ok
    print("%s  %s %s" % ("ok  " if ok else "FAIL", what, val))


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


tmp = tempfile.mkdtemp()
lib = os.path.join(tmp, "lib")                  # stands in for /usr/lib/bpss-assistant
write(os.path.join(lib, "bpss_assistant", "__init__.py"), "")
write(os.path.join(lib, "bpss_assistant", "__main__.py"),
      "import json, sys\nprint('INSTALLED', json.dumps(sys.argv[1:]))\n")
cwd = os.path.join(tmp, "somewhere")            # where it's started from: planted modules
write(os.path.join(cwd, "bpss_assistant", "__init__.py"), "")
write(os.path.join(cwd, "bpss_assistant", "__main__.py"), "print('PLANTED package')\n")
write(os.path.join(cwd, "json.py"), "print('PLANTED json')\ndumps = lambda x: 'planted'\n")

with open(LAUNCHER, encoding="utf-8") as f:
    script = f.read()
check("launcher sets the install folder", "/usr/lib/bpss-assistant" in script)
copy = os.path.join(tmp, "bpss-assistant")
write(copy, script.replace("/usr/lib/bpss-assistant", lib))
env = dict(os.environ, BPSS_PYTHON=sys.executable)
env.pop("PYTHONPATH", None)
env.pop("PYTHONSAFEPATH", None)
r = subprocess.run(["sh", copy, "--background"], cwd=cwd, env=env, capture_output=True, text=True, timeout=30)
out = r.stdout + r.stderr
check("it starts", r.returncode == 0, repr(out))
check("the installed package runs, not the planted one", out.startswith("INSTALLED") and "PLANTED package" not in out, repr(out))
check("the planted json.py is never imported", "PLANTED json" not in out and '["--background"]' in out, repr(out))

with open(os.path.join(ROOT, "pi", "Dockerfile"), encoding="utf-8") as f:
    cmd = [ln for ln in f if ln.startswith("CMD")]
check("the Kodi box's image starts it the same way", cmd and '"-P"' in cmd[-1], cmd)

print("FAILED: %d" % fails if fails else "all ok")
sys.exit(1 if fails else 0)
