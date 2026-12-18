"""The desk card and the listening card go on the main screen: the primary one, else the one
furthest top-left, whatever order GDK lists the screens in (that order can change when the screens
wake from the screensaver). Stand-in monitors, no display needed."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from bpss_assistant import card  # noqa: E402


class Geo:
    def __init__(self, x, y):
        self.x, self.y = x, y


class Mon:
    def __init__(self, name, x, y):
        self.name, self.g = name, Geo(x, y)

    def get_geometry(self):
        return self.g


class Disp:
    def __init__(self, mons, primary=None):
        self.mons, self.primary = mons, primary

    def get_primary_monitor(self):
        return self.primary

    def get_n_monitors(self):
        return len(self.mons)

    def get_monitor(self, i):
        return self.mons[i]


left, right = Mon("HDMI-A-0", 0, 0), Mon("HDMI-1-0", 1920, 0)
cases = [
    ("primary left, listed first", Disp([left, right], left), "HDMI-A-0"),
    ("primary left, listed second (after a wake)", Disp([right, left], left), "HDMI-A-0"),
    ("primary right", Disp([left, right], right), "HDMI-1-0"),
    ("no primary, right listed first", Disp([right, left]), "HDMI-A-0"),
    ("no primary, stacked", Disp([Mon("low", 0, 1080), Mon("top", 0, 0)]), "top"),
    ("one screen", Disp([right]), "HDMI-1-0"),
]
fails = 0
for what, disp, want in cases:
    got = card.main_monitor(disp).name
    ok = got == want
    fails += not ok
    print("%s  %s: %s" % ("ok  " if ok else "FAIL", what, got))
none = card.main_monitor(Disp([]))
fails += none is not None
print("%s  no screens: %r" % ("ok  " if none is None else "FAIL", none))
print("%d failed" % fails)
sys.exit(1 if fails else 0)
