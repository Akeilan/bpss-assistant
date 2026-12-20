"""Timers, alarms and reminders survive the Assistant crashing: mid-alert, mid-snooze, and with a
lost or broken items.json (the backup copy). A crash is simulated by dropping the running brain
without letting it finish anything, then building a new store and brain from what's on disk.
Run: python3 tests/test_crash_restore.py"""
import datetime as dt
import json
import os
import sys
import tempfile
import time

T = tempfile.mkdtemp(prefix="asst-crash-")
os.environ["BPSS_ASSISTANT_CONFIG"] = os.path.join(T, "cfg")
os.environ["BPSS_ASSISTANT_DATA"] = os.path.join(T, "data")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from bpss_assistant import brain, store  # noqa: E402

clock = [dt.datetime(2026, 12, 17, 14, 30)]
said = []
fails = count = 0


class Mute:
    def chime(self, w): said.append("<%s>" % w)
    def say(self, t): said.append(t)
    def stop(self): pass
    def ready(self): pass


settings = store.Settings()
settings.update(name="solara")


def check(cond, what, got=None):
    global fails, count
    count += 1
    if not cond:
        fails += 1
        print("FAIL", what, "" if got is None else repr(got))


def start():
    """The Assistant starting: a store and a brain from what's on disk."""
    items = store.Items()
    return items, brain.Brain(settings, items, Mute(), now=lambda: clock[0])


def crash(b):
    """The Assistant dying mid-whatever: nothing of it runs again (no _end, no saves)."""
    b._end = lambda a: None
    if b.alert:
        b.alert.done.set()
    time.sleep(0.05)


def tick(b, seconds=0):
    clock[0] += dt.timedelta(seconds=seconds)
    b.tick()
    time.sleep(0.02)


def on_disk():
    with open(os.path.join(T, "data", "items.json"), encoding="utf-8") as f:
        return json.load(f)["items"]


# ---- a timer goes off, the Assistant crashes while it rings: it rings again after the restart
items, b = start()
r, _ = b.handle("Solara, set a timer for 1 minute called tea")
tick(b, 61)
check(b.alert is not None and "tea timer is done" in b.alert.text, "the timer goes off", b.alert and b.alert.text)
check(len(on_disk()) == 1 and on_disk()[0].get("ringing"), "while it rings it's still saved, marked ringing", on_disk())
check(items.of("timer") == [], "to everyone else a ringing timer is already gone (no negative time left)")
r, _ = b.handle("Solara, how long is left")
check(r == "You don't have any timers.", "'how long is left' while it rings", r)
crash(b)
items, b = start()
tick(b, 1)
check(b.alert is not None and "tea timer is done" in b.alert.text, "after the crash it goes off again", b.alert and b.alert.text)
b.stop_alert()
check(on_disk() == [], "stopped: now it's gone from disk", on_disk())

# ---- the same, restarted much later: it still goes off, as a missed one
items, b = start()
b.handle("Solara, set a timer for 2 minutes")
tick(b, 121)
crash(b)
clock[0] += dt.timedelta(minutes=30)
items, b = start()
tick(b)
check(b.alert is not None and b.alert.text.startswith("While the computer was off"), "a long-dead restart reports it as missed",
      b.alert and b.alert.text)
b.stop_alert()
check(on_disk() == [], "and it's gone once stopped")

# ---- an alarm rings, is snoozed, then the Assistant crashes: the snoozed alarm is still there
items, b = start()
r, _ = b.handle("Solara, wake me up at 3:15 pm")
clock[0] = clock[0].replace(hour=15, minute=15, second=1)
tick(b)
check(b.alert is not None and b.alert.item.get("alarm"), "the alarm goes off", b.alert and b.alert.text)
r = b.snooze(300)
check(r == "Snoozed for 5 minutes.", "snooze reply", r)
d = on_disk()
check(len(d) == 1 and d[0].get("snoozed") and d[0].get("alarm") and not d[0].get("ringing"), "only the snoozed alarm is saved", d)
crash(b)
items, b = start()
tick(b, 301)
check(b.alert is not None and b.alert.item.get("alarm"), "after the crash the snoozed alarm goes off", b.alert and b.alert.text)
b.stop_alert()
check(on_disk() == [], "stopped: gone")

# ---- a weekly schedule rings and the Assistant crashes: it rings again, then moves to next week
items, b = start()
r, _ = b.handle("Solara, remind me every thursday at 4 pm to water the plants")
first = items.of("schedule")
check(len(first) == 1, "the schedule is made", r)
clock[0] = dt.datetime.fromtimestamp(first[0]["due"]) + dt.timedelta(seconds=1)
tick(b)
check(b.alert is not None and "water the plants" in b.alert.text, "the schedule goes off", b.alert and b.alert.text)
check(items.of("schedule") == [], "while it rings it's out of the lists")
crash(b)
items, b = start()
tick(b, 1)
check(b.alert is not None and "water the plants" in b.alert.text, "after the crash it goes off again", b.alert and b.alert.text)
b.stop_alert()
s = items.of("schedule")
check(len(s) == 1 and not s[0].get("ringing") and s[0]["due"] - first[0]["due"] == 7 * 86400,
      "stopped: back in the lists, next week", s)
items.remove([i["id"] for i in items.of("schedule")])

# ---- cancelling the ringing reminder while it rings doesn't bring it back
items, b = start()
b.handle("Solara, remind me in 1 minute to call mum")
tick(b, 61)
r, _ = b.handle("Solara, cancel my reminder")
check(r == "You don't have any reminders.", "cancel while ringing: the same answer as before", r)
b.stop_alert()
check(on_disk() == [], "stopped: the one-off reminder is gone", on_disk())

# ---- the backup copy: a broken items.json is kept aside and the backup is used
items, b = start()
b.handle("Solara, set a timer for 10 minutes called bread")
b.handle("Solara, remind me at 6 pm to feed the cat")
crash(b)
path = os.path.join(T, "data", "items.json")
with open(path, "w") as f:
    f.write('{"items": [{"id": "x", "ki')                # (half a file)
items, b = start()
labels = sorted(i["label"] for i in items.of("timer", "remind"))
check(labels == ["bread", "feed the cat"], "broken file: restored from the backup", labels)
broken = [n for n in os.listdir(os.path.join(T, "data")) if n.startswith("items.json.broken-")]
check(len(broken) == 1, "the broken file is kept, not overwritten", os.listdir(os.path.join(T, "data")))
check(not os.path.exists(path), "items.json waits for the next save to be written again")

# ---- items.json missing altogether: the backup is used
crash(b)
os.remove(path) if os.path.exists(path) else None
items, b = start()
labels = sorted(i["label"] for i in items.of("timer", "remind"))
check(labels == ["bread", "feed the cat"], "missing file: restored from the backup", labels)
b.handle("Solara, cancel all timers")
check(sorted(i["label"] for i in on_disk()) == ["feed the cat"], "and saving goes on normally", on_disk())
with open(path + ".bak", encoding="utf-8") as f:
    check([i["label"] for i in json.load(f)["items"]] == ["feed the cat"], "the backup follows every save")

print("%d checks, %d failed" % (count, fails))
sys.exit(1 if fails else 0)
