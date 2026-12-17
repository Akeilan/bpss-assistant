"""The card, the tray menu and the music frame on the test display, with a stand-in listener (the
microphone is never opened), a silent music frame and a throwaway web profile.
Run: DISPLAY=:7 python3 tests/ui_card.py OUTDIR"""
import datetime as dt
import os
import subprocess
import sys
import tempfile
import threading
import time

T = tempfile.mkdtemp(prefix="asst-card-")
os.environ.update(BPSS_ASSISTANT_APP_ID="org.bpss.AssistantTest", BPSS_ASSISTANT_CONFIG=os.path.join(T, "cfg"), BPSS_ASSISTANT_DATA=os.path.join(T, "data"),
                  XDG_CONFIG_HOME=os.path.join(T, "xdg"), BPSS_ASSISTANT_SILENT_WEB="1", BPSS_THEME="dark")
OUT = sys.argv[1]
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from gi.repository import GLib  # noqa: E402
from bpss_assistant import app as A, hearing, music, store  # noqa: E402

s = store.Settings()
s.update(name="Jeeves")
s.save()
now = dt.datetime.now()
it = store.Items()
it.add("timer", "pasta", now.timestamp() + 435, length=600)
it.add("remind", "take the bins out", (now + dt.timedelta(hours=2)).timestamp())
it.add("every", "drink water", now.timestamp() + 1700, every=2700)


class StubEars:
    error = model = None
    alerting = speaking = listen_now = False
    teach = None

    def __init__(self, settings, on_state, **kw):
        self.restart = threading.Event()
        on_state("wake")

    def start(self):
        pass

    def stop(self):
        pass


hearing.Ears = StubEars
app = A.AssistantApp()
fails = []


def check(c, what, got=""):
    print("ok  " if c else "FAIL", what, got, flush=True)
    if not c:
        fails.append(what)


def shot(name, win):
    subprocess.run(["import", "-display", os.environ["DISPLAY"], "-window", str(win.get_window().get_xid()),
                    os.path.join(OUT, name + ".png")])


def js(code):
    box, ev = [None], threading.Event()

    def run():
        def fin(v, r):
            try:
                box[0] = v.evaluate_javascript_finish(r).to_string()
            except Exception as e:      # noqa: BLE001
                box[0] = "err %s" % e
            ev.set()
        app.player.view.evaluate_javascript(code, -1, None, None, None, fin)
        return False
    GLib.idle_add(run)
    ev.wait(10)
    return box[0]


def wait_for(fn, secs):
    t0 = time.time()
    while time.time() - t0 < secs:
        r = fn()
        if r:
            return r
        time.sleep(0.5)
    return None


def script():
    time.sleep(2)
    check(app.card.get_visible(), "the card shows at start")
    pos = app.card.get_window().get_origin()
    check(tuple(pos)[1:] == (24, 24), "top left, 24 px in", tuple(pos))
    check((app.card.get_allocated_width(), app.card.get_allocated_height()) == (408, 307), "408 x 307",
          (app.card.get_allocated_width(), app.card.get_allocated_height()))
    check(app.window is None, "no window when started in the background")
    import bpss_assistant.player as PL
    def menu_labels():
        menu = app.tray_menu()          # held until its labels are read
        return [m.get_label() for m in menu.get_children()]
    labels = PL.call(menu_labels)
    check("Settings…" in labels and "Mute" in labels and "Music" in labels, "the tray menu", labels)
    shot("card-idle", app.card)

    reply = music.play("blue train john coltrane")
    check(reply.startswith("Playing Blue Train"), "play by name", reply)
    # a fresh profile meets Google's cookie question first: in this throwaway profile, decline it
    wait_for(lambda: "consent" in (app.player.view.get_uri() or "") or app.player.now(), 20)
    if "consent" in (app.player.view.get_uri() or ""):
        check(app.player.win.get_visible(), "the cookie question is shown to answer")
        reject = "(()=>{const b=[...document.querySelectorAll('button')].find(b=>/^\\s*Reject all\\s*$/i.test(b.innerText));if(b){b.click();return 'declined'}return ''})()"
        print("consent:", wait_for(lambda: js(reject), 20))
    st = wait_for(lambda: app.player.now() if (app.player.now() or {}).get("playing") else None, 60)
    check(bool(st), "the frame plays the song", st)
    time.sleep(3)
    shot("music-frame", app.player.win)
    GLib.idle_add(app.card.queue_draw)
    time.sleep(1)
    shot("card-playing", app.card)
    check((app.card.snapshot()["music"] or {}).get("playing"), "the card shows it playing")

    check(music.pause_if_playing(), "paused while listening")
    check(wait_for(lambda: app.player.now() and not app.player.now().get("playing"), 6), "it stopped")
    music.resume()
    check(wait_for(lambda: (app.player.now() or {}).get("playing"), 8), "and goes on after")
    GLib.idle_add(lambda: app.card_action("playpause") and False)
    check(wait_for(lambda: app.player.now() and not app.player.now().get("playing"), 6), "card pause button")
    GLib.idle_add(lambda: app.card_action("playpause") and False)
    check(wait_for(lambda: (app.player.now() or {}).get("playing"), 8), "card play button")
    wait_for(lambda: not (app.player.now() or {}).get("ad"), 40)
    before = (app.player.now() or {}).get("title")
    music.control("next")
    after = wait_for(lambda: (app.player.now() or {}).get("title") if (app.player.now() or {}).get("title") != before else None, 25)
    check(bool(after), "next song", (before, after))
    uri_before = app.player.view.get_uri()
    music.play("night moves bob seger")
    time.sleep(4)
    check("watch" in (app.player.view.get_uri() or "") and app.player.view.get_uri() != uri_before,
          "the next request plays in the same frame", app.player.view.get_uri())
    GLib.idle_add(lambda: app.player._closing() and False)
    time.sleep(1)
    check(app.player.now() is None and not app.player.win.get_visible(), "closing the frame stops it")
    print("%d failed" % len(fails), flush=True)
    GLib.idle_add(app.quit_all)


GLib.timeout_add(500, lambda: (threading.Thread(target=script, daemon=True).start(), False)[1])
code = app.run([sys.argv[0], "--background"])
sys.exit(1 if fails else 0)
