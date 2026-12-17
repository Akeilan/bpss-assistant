"""Screenshots of the Assistant on a test display, with a stand-in listener (the microphone is never
opened) and sample timers, reminders and schedules. Run: tests/ui_shots.sh <out dir>"""
import datetime as dt
import os
import subprocess
import sys
import tempfile

T = tempfile.mkdtemp(prefix="asst-ui-")
os.environ["BPSS_ASSISTANT_APP_ID"] = "org.bpss.AssistantTest"
os.environ["BPSS_ASSISTANT_CONFIG"] = os.path.join(T, "cfg")
os.environ["BPSS_ASSISTANT_DATA"] = os.path.join(T, "data")
os.environ["XDG_CONFIG_HOME"] = os.path.join(T, "xdg")
OUT = sys.argv[1]
MODE = sys.argv[2] if len(sys.argv) > 2 else "light"
os.environ["BPSS_THEME"] = MODE
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))

from gi.repository import GLib  # noqa: E402
from bpss_assistant import app as A, hearing, store  # noqa: E402

s = store.Settings()
s.update(name="Solara" if MODE != "first" else "", muted=False)
s.save()
now = dt.datetime.now()
it = store.Items()
it.add("timer", "pasta", now.timestamp() + 462, length=600)
it.add("timer", "tea", now.timestamp() + 130, length=240)
it.add("remind", "take the bins out", now.replace(hour=19, minute=0, second=0).timestamp() if now.hour < 19 else (now + dt.timedelta(hours=3)).timestamp())
it.add("every", "drink water", now.timestamp() + 1700, every=2700, until=(now + dt.timedelta(hours=4)).timestamp())
it.add("schedule", "put the recycling out", store.next_scheduled({"days": [1], "time": [19, 0]}, now).timestamp(),
       rule={"days": [1], "time": [19, 0]})
it.add("schedule", "pay the rent", store.next_scheduled({"monthly": 1, "time": [9, 0]}, now).timestamp(),
       rule={"monthly": 1, "time": [9, 0]})


class StubEars:
    error = None
    model = None
    alerting = speaking = listen_now = False
    teach = None

    def __init__(self, settings, on_state, **kw):
        self.restart = __import__("threading").Event()
        on_state("wake")

    def start(self):
        pass

    def stop(self):
        pass


hearing.Ears = StubEars
app = A.AssistantApp()


def shot(name, xid=None):
    target = ["-window", "root"] if xid is None else ["-window", str(xid)]
    subprocess.run(["import", "-display", os.environ["DISPLAY"]] + target + [os.path.join(OUT, "%s-%s.png" % (MODE, name))])


def steps():
    if MODE != "first" and app.window is None:
        app.present_window()            # a first start shows only the card and the tray
        yield 600
    w = app.window
    if MODE == "first":
        yield 1500
        shot("settings")
        return
    w.show_heard("Solara, set a timer for ten minutes called pasta", "Pasta timer, 10 minutes, starting now.")
    yield 1200
    shot("main", w.get_window().get_xid())
    app.bubble.show_listening()
    yield 600
    shot("bubble-listening")
    app.bubble.show_alert("Your pasta timer is done.")
    yield 600
    shot("bubble-alert")
    app.bubble.hide()
    from bpss_assistant.setup import SettingsDialog
    d = SettingsDialog(app, parent=w)
    yield 800
    shot("settings", d.get_window().get_xid())
    d.destroy()


def run():
    gen = steps()

    def nxt():
        try:
            GLib.timeout_add(next(gen), nxt)
        except StopIteration:
            app.quit_all()
        return False
    GLib.timeout_add(500, nxt)


app.connect("activate", lambda *_: None)
GLib.idle_add(run)
sys.exit(app.run([sys.argv[0]]))
