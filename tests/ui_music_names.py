"""Artist shuffle and the artist in 'Playing …' replies, in the real music frame on the test display
(a stand-in listener, a silent frame, a throwaway web profile; Google's cookie question declined).
Run: DISPLAY=:7 python3 tests/ui_music_names.py"""
import os
import sys
import tempfile
import threading
import time

T = tempfile.mkdtemp(prefix="asst-names-")
os.environ.update(BPSS_ASSISTANT_APP_ID="org.bpss.AssistantTest", BPSS_ASSISTANT_CONFIG=os.path.join(T, "cfg"),
                  BPSS_ASSISTANT_DATA=os.path.join(T, "data"), XDG_CONFIG_HOME=os.path.join(T, "xdg"),
                  BPSS_ASSISTANT_SILENT_WEB="1")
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


def script():
    time.sleep(2)
    # the throwaway profile meets the cookie question first: decline it, then begin
    from bpss_assistant import player as P
    P.call(app.player.play_id, "ZYUql_ZPHrc")
    wait_for(lambda: "consent" in (app.player.view.get_uri() or "") or app.player.now(), 20)
    if "consent" in (app.player.view.get_uri() or ""):
        reject = "(()=>{const b=[...document.querySelector('body').querySelectorAll('button')].find(b=>/^\\s*Reject all\\s*$/i.test(b.innerText));if(b){b.click();return 'declined'}return ''})()"
        print("consent:", wait_for(lambda: js(reject), 20), flush=True)
        time.sleep(4)

    t0 = time.time()
    r = music.play("great expectations by olivia rodrigo")
    print("   reply in %.1fs: %s" % (time.time() - t0, r), flush=True)
    check(r.startswith("Playing ") and " by " in r, "a song reply names the artist", r)

    t0 = time.time()
    r = music.shuffle("zach bryan", "Shuffle songs by Zach Bryan.")
    print("   reply in %.1fs: %s" % (time.time() - t0, r), flush=True)
    check(r.startswith("Shuffling Zach Bryan."), "artist shuffle", r)
    queue = wait_for(lambda: [a for a in (app.player.now() or {}).get("queue") or [] if a][:5] or None, 20) or []
    print("   queue:", queue, flush=True)
    by = sum(1 for a in queue if "zach bryan" in a.lower())
    check(len(queue) >= 3 and by >= len(queue) - 1, "the shuffle queues the artist's songs (%d of %d)" % (by, len(queue)), queue)
    # YouTube Music's "leave page?" question, raised the way it raises it, must not stop the next song
    asked = []
    real = app.player._dialog
    app.player._dialog = lambda v, d: (asked.append(d.get_dialog_type()), real(v, d))[1]
    GLib.idle_add(lambda: (app.player.view.disconnect_by_func(real), app.player.view.connect("script-dialog", app.player._dialog), False)[2])
    time.sleep(0.5)
    js("(() => { window.addEventListener('beforeunload', e => { e.preventDefault(); e.returnValue = ''; }); document.body.click(); return 'set'; })()")
    r = music.play("redemption song bob marley")
    print("   reply:", r, flush=True)
    check(r.startswith("Playing Redemption Song") and "Marley" in r, "the next song plays past the leave-page question", r)
    print("   page dialogs raised:", asked, flush=True)

    # hearing the name: the pause is confirmed by the page before Jeeves listens
    wait_for(lambda: app.player.playing(), 30)
    t0 = time.time()
    was = music.pause_if_playing()
    took = time.time() - t0
    state = js("(() => String(document.querySelector('video').paused))()")
    print("   pause confirmed in %.2fs, page says paused=%s" % (took, state), flush=True)
    check(was and state == "true", "the pause is confirmed before listening")
    music.resume()

    r = music.shuffle("qzxv nonexistent artist wplk", None)
    print("   reply:", r, flush=True)
    print("%d failed" % len(fails), flush=True)
    GLib.idle_add(app.quit_all)


GLib.timeout_add(500, lambda: (threading.Thread(target=script, daemon=True).start(), False)[1])
app.run([sys.argv[0], "--background"])
sys.exit(1 if fails else 0)
