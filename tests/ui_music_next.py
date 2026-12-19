"""Next / previous by voice, in the real music frame on the test display (a stand-in listener, a
silent frame, a throwaway web profile): the song must really change and play on, a skip the page
ignores is said, and Next is found in either of YouTube Music's two players (the old player bar or
the newer controls; which one a page load gets varies, so run it a few times).
Run: DISPLAY=:7 python3 tests/ui_music_next.py"""
import os
import sys
import tempfile
import threading
import time

T = tempfile.mkdtemp(prefix="asst-skip-")
os.environ.update(BPSS_ASSISTANT_APP_ID="org.bpss.AssistantTest", BPSS_ASSISTANT_CONFIG=os.path.join(T, "cfg"),
                  BPSS_ASSISTANT_DATA=os.path.join(T, "data"), XDG_CONFIG_HOME=os.path.join(T, "xdg"),
                  BPSS_ASSISTANT_SILENT_WEB="1", BPSS_ASSISTANT_DEBUG="1")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from bpss_assistant import app as A, hearing, music, store  # noqa: E402
from gi.repository import GLib  # noqa: E402

s = store.Settings()
s.update(name="Jeeves", card=False)
s.save()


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
    print("ok  " if c else "FAIL", what, "" if c else got, flush=True)
    if not c:
        fails.append(what)


def js(code):
    box, ev = [None], threading.Event()

    def run():
        app.player._js(code, lambda out: (box.__setitem__(0, out), ev.set()))
        return False
    GLib.idle_add(run)
    ev.wait(10)
    return box[0]


def wait_for(fn, secs):
    t = time.time()
    while time.time() - t < secs:
        v = fn()
        if v:
            return v
        time.sleep(0.5)
    return None



def status():
    st = app.player.now() or {}
    return {k: st.get(k) for k in ("song", "title", "playing", "vid", "list", "ad")}


def script():
    time.sleep(2)
    from bpss_assistant import player as P
    P.call(app.player.play_id, "ZYUql_ZPHrc")
    wait_for(lambda: "consent" in (app.player.view.get_uri() or "") or app.player.now(), 20)
    if "consent" in (app.player.view.get_uri() or ""):
        reject = "(()=>{const b=[...document.querySelector('body').querySelectorAll('button')].find(b=>/^\\s*Reject all\\s*$/i.test(b.innerText));if(b){b.click();return 'declined'}return ''})()"
        print("consent:", wait_for(lambda: js(reject), 20), flush=True)
        time.sleep(4)
    r = app.brain.handle("play mary did you know by pentatonix") if hasattr(app.brain, "handle") else music.play("mary did you know by pentatonix")
    print("reply:", r, flush=True)
    wait_for(lambda: app.player.playing(), 30)
    wait_for(lambda: not (app.player.now() or {}).get("ad") and app.player.playing(), 90)
    time.sleep(3)
    print("before:", status(), flush=True)
    # hidden, as when it plays minimised on the desktop
    import subprocess
    xid = P.call(lambda: app.player.win.get_window().get_xid())
    subprocess.run(["xdotool", "windowunmap", str(xid)], capture_output=True)
    time.sleep(2)
    def ask(label, said="Next song."):
        app._on_state("command")
        r = app.brain.handle(said)
        app._unpause()
        time.sleep(1)
        st = status()
        print(label, "reply:", repr(r[0]), "->", st, flush=True)
        return r[0], st
    print("variant:", js("(() => document.querySelector('ytmusic-player-bar') ? 'classic' : document.querySelector('ytmusic-wiz-player-controls') ? 'wiz' : 'other')()"), flush=True)
    before = status()
    r, st = ask("[normal]")
    check(r == "" and st["vid"] != before["vid"] and st["playing"], "next moves on and plays", (r, st))
    time.sleep(4)
    before = status()
    real = P.CONTROL_JS["next"]
    P.CONTROL_JS["next"] = "(() => 'ignored')()"
    r, st = ask("[ignored]")
    P.CONTROL_JS["next"] = real
    check(r == "I couldn't skip that song." and st["vid"] == before["vid"] and st["playing"],
          "a skip the page ignores is said, and the song goes on", (r, st))
    time.sleep(3)
    before = status()
    print("strip:", js("(() => { const b = document.querySelector('ytmusic-player-bar .next-button'); if (!b) return 'no classic bar'; b.classList.remove('next-button'); return 'stripped'; })()"), flush=True)
    r, st = ask("[label only]")
    check(r == "" and st["vid"] != before["vid"] and st["playing"], "next found by its label", (r, st))

    # "previous song" well into a song goes back a song (YouTube Music's own button only restarts it)
    back_to = before["vid"]
    wait_for(lambda: (app.player.now() or {}).get("time", 0) > 8, 30)
    r, st = ask("[previous]", "Previous song.")
    check(r == "" and st["vid"] == back_to and st["playing"], "previous goes back a song and plays", (r, st))

    # on the first song there's nothing before it: said, and the song goes on
    music.play("for what it's worth buffalo springfield")
    wait_for(lambda: (app.player.now() or {}).get("time", 0) > 6 and not (app.player.now() or {}).get("ad"), 90)
    first = status()
    r, st = ask("[first song]", "Previous song.")
    check(r == "There's no song before this one." and st["vid"] == first["vid"] and st["playing"],
          "previous on the first song is said, and it plays on", (r, st))
    print("%d failed" % len(fails), flush=True)
    GLib.idle_add(app.quit_all)


GLib.timeout_add(500, lambda: (threading.Thread(target=script, daemon=True).start(), False)[1])
app.run([sys.argv[0], "--background"])
sys.exit(1 if fails else 0)
