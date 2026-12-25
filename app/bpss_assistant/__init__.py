"""Assistant: a voice assistant for timers, reminders, schedules and music, part of the Basic
Productivity Software Suite. Everything it hears is understood on this computer."""
import os
import sys

VERSION = "0.3.10"
APP_ID = os.environ.get("BPSS_ASSISTANT_APP_ID") or "org.bpss.Assistant"     # tests run as their own app
APP_NAME = "BPSS Assistant"

HERE = os.path.dirname(os.path.abspath(__file__))
# installed: /usr/lib/bpss-assistant/{bpss_assistant,vendor,models}; from source: third_party/
_ROOT = os.path.dirname(HERE)
_SRC = os.path.join(os.path.dirname(_ROOT), "third_party")


def _first(*paths):
    for p in paths:
        if p and os.path.isdir(p):
            return p
    return paths[-1]


VENDOR = _first(os.environ.get("BPSS_ASSISTANT_VENDOR"), os.path.join(_ROOT, "vendor"),
                os.path.join(_SRC, "venv", "lib", "python%d.%d" % sys.version_info[:2], "site-packages"))
MODELS = _first(os.environ.get("BPSS_ASSISTANT_MODELS"), os.path.join(_ROOT, "models"), os.path.join(_SRC, "models"))
SHARE = _first(os.environ.get("BPSS_ASSISTANT_SHARE"), "/usr/share/bpss-assistant",
               os.path.join(os.path.dirname(_ROOT), "share"))

if VENDOR not in sys.path:
    sys.path.insert(0, VENDOR)


def config_dir():
    d = os.environ.get("BPSS_ASSISTANT_CONFIG") or os.path.join(
        os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "bpss-assistant")
    os.makedirs(d, exist_ok=True)
    return d


def data_dir():
    d = os.environ.get("BPSS_ASSISTANT_DATA") or os.path.join(
        os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "bpss-assistant")
    os.makedirs(d, exist_ok=True)
    return d
