"""Settings from the tray menu, clicked for real on the test display, twice over (found live: the
dialog opened from inside the menu's click vanished, and the tray menu never opened again).
Run: DISPLAY=:7 python3 tests/ui_tray_settings.py"""
import os
import subprocess
import sys
import tempfile
import threading
import time

T = tempfile.mkdtemp(prefix="asst-tray-")
os.environ.update(BPSS_ASSISTANT_APP_ID="org.bpss.AssistantTest", BPSS_ASSISTANT_CONFIG=os.path.join(T, "cfg"), BPSS_ASSISTANT_DATA=os.path.join(T, "data"),
                  XDG_CONFIG_HOME=os.path.join(T, "xdg"), BPSS_ASSISTANT_SILENT_WEB="1")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from bpss_assistant import app as A, hearing, store  # noqa: E402
from gi.repository import GLib, Gdk, Gtk  # noqa: E402

s = store.Settings()
s.update(name="Jeeves")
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


def on_main(fn):
    box, ev = [None], threading.Event()

    def run():
        box[0] = fn()
        ev.set()
        return False
    GLib.idle_add(run)
    ev.wait(10)
    return box[0]


def click(x, y):
    subprocess.run(["xdotool", "mousemove", str(x), str(y), "click", "1"], env=dict(os.environ), check=False)


def wait_for(fn, secs):
    t = time.time()
    while time.time() - t < secs:
        v = fn()
        if v:
            return v
        time.sleep(0.2)
    return None


def settings_open():
    d = getattr(app, "_settings_dialog", None)
    return on_main(lambda: bool(d and d.get_mapped()))


def open_menu_and_click_settings(round_):
    menu = [None]

    def pop():
        m = app.tray_menu()
        menu[0] = m
        m.popup_at_widget(app.card, Gdk.Gravity.NORTH_WEST, Gdk.Gravity.NORTH_WEST, None)
        return True
    on_main(pop)
    shown = wait_for(lambda: on_main(lambda: menu[0].get_mapped()), 5)
    check(shown, "round %d: the tray menu opens" % round_)
    if not shown:
        return
    time.sleep(0.4)

    def where():
        item = [i for i in menu[0].get_children() if i.get_label() == "Settings…"][0]
        a = item.get_allocation()
        x, y = menu[0].get_toplevel().get_window().get_origin()[1:]
        return x + a.x + a.width // 2, y + a.y + a.height // 2
    x, y = on_main(where)
    click(x, y)
    check(wait_for(settings_open, 5), "round %d: Settings opens from it" % round_)
    time.sleep(1.5)
    check(settings_open(), "round %d: and stays open" % round_)
    check(on_main(lambda: not menu[0].get_mapped()), "round %d: the menu has closed" % round_)


def script():
    time.sleep(2)
    open_menu_and_click_settings(1)
    on_main(lambda: app._settings_dialog.response(Gtk.ResponseType.CANCEL))
    check(wait_for(lambda: not settings_open(), 5), "Cancel closes Settings")
    open_menu_and_click_settings(2)
    on_main(lambda: app.show_settings())
    time.sleep(0.5)
    n = on_main(lambda: sum(1 for w in Gtk.Window.list_toplevels() if w.get_mapped() and "settings" in (w.get_title() or "").lower()))
    check(n == 1, "a second Settings click brings the same one forward", n)
    on_main(lambda: app._settings_dialog.response(Gtk.ResponseType.OK))
    check(wait_for(lambda: not settings_open(), 5), "Save closes Settings")
    open_menu_and_click_settings(3)
    on_main(lambda: app._settings_dialog.response(Gtk.ResponseType.CANCEL))
    print("%d failed" % len(fails), flush=True)
    GLib.idle_add(app.quit_all)


GLib.timeout_add(500, lambda: (threading.Thread(target=script, daemon=True).start(), False)[1])
app.run([sys.argv[0], "--background"])
sys.exit(1 if fails else 0)
