"""Settings and the list of timers, reminders and schedules, kept as JSON in the user's own folders
(settings in ~/.config/bpss-assistant, the list in ~/.local/share/bpss-assistant). Every save writes
beside the file and renames over it, so a crash never leaves half a file."""
import datetime as dt
import json
import os
import threading
import uuid

from . import config_dir, data_dir

DEFAULT_VOLUME = 0.3

DEFAULTS = {
    "name": "",                 # what it answers to; "" until the first-run setup
    "heard_as": [],             # how the listening model hears the name, when taught (C: teach)
    "mic": "",                  # a PipeWire source name; "" = the system's default input
    "speaker": "",              # a PipeWire sink name for its voice and chimes; "" = the system's default output
    "echo_cancel": True,        # take this machine's own sound (music, its voice) out of the mic (aec.py)
    "voice": "en_US-ljspeech-medium",
    "volume": 0.3,              # a new setup starts at 30 % until it's changed (the user's rule)
    "sensitivity": 0.75,        # how sure the wake-word match must be, 0.5 .. 0.95
    "muted": False,
    "autostart": True,
    "card": True,               # the desk card in the top-left corner
    "chime": True,
    "snooze_minutes": 9,
    "theme": "auto",
    "locations": [],            # where it is ("Lara's room", "Kids' rooms"): messages find it by them
    "weather_place": None,      # {name, short, lat, lon}: the town for the weather, set in Settings            # auto | light | dark
}


def _write(path, data):
    tmp = path + ".new"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


class Settings(dict):
    def __init__(self):
        super().__init__(DEFAULTS)
        self.path = os.path.join(config_dir(), "settings.json")
        try:
            with open(self.path, encoding="utf-8") as f:
                self.update({k: v for k, v in json.load(f).items() if k in DEFAULTS})
        except (OSError, ValueError):
            pass

    def set(self, key, value):
        self[key] = value
        self.save()

    def save(self):
        _write(self.path, dict(self))


class Items:
    """Timers, one-off reminders, interval reminders and schedules. Each is a dict:
    id, kind (timer | remind | every | schedule), label, due (epoch seconds of the next time it goes
    off), and for 'every': every (seconds), until (epoch or None); for 'schedule': rule
    ({days: [0..6]} or {monthly: n}, with time: [h, m]); timers keep length (seconds)."""

    def __init__(self):
        self.path = os.path.join(data_dir(), "items.json")
        self.lock = threading.RLock()
        self.items = []
        self.listeners = []
        try:
            with open(self.path, encoding="utf-8") as f:
                self.items = json.load(f).get("items", [])
        except (OSError, ValueError):
            self.items = []

    def save(self):
        with self.lock:
            _write(self.path, {"items": self.items, "format": 1})
        for f in list(self.listeners):
            f()

    def add(self, kind, label, due, **extra):
        it = {"id": uuid.uuid4().hex[:10], "kind": kind, "label": label, "due": due, "created": dt.datetime.now().timestamp()}
        it.update(extra)
        with self.lock:
            self.items.append(it)
        self.save()
        return it

    def remove(self, ids):
        ids = set(ids)
        with self.lock:
            self.items = [i for i in self.items if i["id"] not in ids]
        self.save()

    def update(self, iid, **fields):
        with self.lock:
            for i in self.items:
                if i["id"] == iid:
                    i.update(fields)
        self.save()

    def of(self, *kinds):
        with self.lock:
            return sorted([dict(i) for i in self.items if i["kind"] in kinds], key=lambda i: i["due"] or 0)


def next_scheduled(rule, after):
    """The next time a schedule goes off after the datetime 'after'."""
    h, m = rule.get("time", [9, 0])
    if "monthly" in rule:
        day = int(rule["monthly"])
        y, mo = after.year, after.month
        for _ in range(14):
            import calendar
            d = min(day, calendar.monthrange(y, mo)[1])
            cand = dt.datetime(y, mo, d, h, m)
            if cand > after:
                return cand
            mo += 1
            if mo > 12:
                y, mo = y + 1, 1
        return None
    days = rule.get("days") or list(range(7))
    for k in range(0, 8):
        cand = (after + dt.timedelta(days=k)).replace(hour=h, minute=m, second=0, microsecond=0)
        if cand > after and cand.weekday() in days:
            return cand
    return None


def describe_rule(rule):
    """'Tuesdays at 7 pm', 'Weekdays at 8 am', 'Every day at 9 pm', 'On the 1st of each month at 9 am'."""
    from .words import say_time, DAYS
    h, m = rule.get("time", [9, 0])
    clock = say_time(dt.datetime(2000, 1, 1, h, m))
    if "monthly" in rule:
        n = int(rule["monthly"])
        suf = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
        return "On the %d%s of each month at %s" % (n, suf, clock)
    days = sorted(rule.get("days") or range(7))
    if days == list(range(7)):
        when = "Every day"
    elif days == [0, 1, 2, 3, 4]:
        when = "Weekdays"
    elif days == [5, 6]:
        when = "Weekends"
    else:
        names = [DAYS[d].capitalize() + "s" for d in days]
        when = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    return "%s at %s" % (when, clock)
