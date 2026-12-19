"""The music frame: BPSS Assistant's own window with YouTube Music in a built-in web view (WebKitGTK).
Every song plays here, in the same frame; play / pause / next / back act on it directly. It keeps its
own cookies (the consent answer, a sign-in) in BPSS Assistant's data folder. Closing the window
stops the music; minimising it keeps it playing.

Everything here runs on the GTK main loop; call() moves a request there from another thread."""
import json
import os
import threading

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import GLib, Gtk, WebKit2  # noqa: E402

from . import APP_NAME, data_dir  # noqa: E402

HOME = "https://music.youtube.com/"

STATUS_JS = """(() => {
  const v = document.querySelector('video');
  const md = navigator.mediaSession && navigator.mediaSession.metadata;
  const bar = document.querySelector('ytmusic-player-bar');
  const t = bar && bar.querySelector('.title');
  const by = bar && bar.querySelector('.byline');
  // the 'Up next' list names the song that's on, even while an advert plays before it
  const q = document.querySelector('ytmusic-player-queue-item[selected]');
  const qs = (sel) => ((q && q.querySelector(sel) || {}).textContent || '').trim();
  const queue = [...document.querySelectorAll('ytmusic-player-queue-item')].slice(0, 6)
    .map(i => ((i.querySelector('.byline') || {}).textContent || '').split('•')[0].trim());
  return JSON.stringify({
    song: qs('.song-title'), by: qs('.byline').split('•')[0].trim(), queue: queue,
    title: (md && md.title) || (t && t.textContent.trim()) || '',
    artist: (md && md.artist) || (by && by.textContent.split('•')[0].trim()) || '',
    playing: !!(v && !v.paused && !v.ended),
    ad: !!document.querySelector('.ad-showing, .ad-interrupting'),
    vid: new URLSearchParams(location.search).get('v') || '',
    list: new URLSearchParams(location.search).get('list') || '',
    has: !!v, time: v ? v.currentTime : 0,
  });
})()"""

# an artist page's Shuffle button (by its label; else the header's first filled button, which is it)
SHUFFLE_JS = """(() => {
  const all = [...document.querySelectorAll('button')];
  let b = all.find(x => /^(shuffle|willekeurig)/i.test(x.getAttribute('aria-label') || ''));
  if (!b) b = all.find(x => x.className.includes('Filled'));
  if (b) { b.click(); return 'pressed'; }
  return 'none';
})()"""

# the player bar's own buttons, so YouTube Music's queue and its 'up next' stay right
CONTROL_JS = {
    "pause": "(() => { const v = document.querySelector('video'); if (v && !v.paused) { v.pause(); return 'paused'; } return 'already'; })()",
    "resume": "(() => { const v = document.querySelector('video'); if (v && v.paused) { v.play(); return 'playing'; } return v ? 'already' : 'none'; })()",
    "next": None,
    "previous": None,
}

# Next / Previous: the bar's own button by its class, else by its label. YouTube Music serves two
# players: the old ytmusic-player-bar, and (on some page loads, Dec 2026) a new one whose controls are
# ytmusic-wiz-player-controls, with plain labelled buttons and no ytmusic-player-bar at all; only
# looking in the old bar left "next" silently doing nothing there. When no button is found, the
# answer lists the controls' buttons, so the log shows what the page had instead.
_BAR_BUTTON_JS = """(() => {
  const bar = document.querySelector('ytmusic-player-bar') || document.querySelector('ytmusic-wiz-player-controls') ||
    document.querySelector('ytmusic-miniplayer');
  if (!bar) return 'none: no player controls';
  const label = e => e.getAttribute('aria-label') || e.getAttribute('title') || '';
  const b = bar.querySelector('.%(cls)s-button') ||
    [...bar.querySelectorAll('button, yt-icon-button, [role=button]')].find(e => /^(%(words)s)\\b/i.test(label(e)));
  if (b) { b.click(); return '%(name)s'; }
  return 'none: ' + [...bar.querySelectorAll('button')].map(label).filter(Boolean).join(' | ');
})()"""
CONTROL_JS["next"] = _BAR_BUTTON_JS % {"cls": "next", "words": "next|volgende", "name": "next"}
CONTROL_JS["previous"] = _BAR_BUTTON_JS % {"cls": "previous", "words": "previous|vorige", "name": "previous"}


def call(fn, *a, timeout=8.0):
    """Run fn(*a) on the main loop and wait for its result (from any thread)."""
    if threading.current_thread() is threading.main_thread():
        return fn(*a)
    box, done = [None], threading.Event()

    def run():
        try:
            box[0] = fn(*a)
        finally:
            done.set()
        return False
    GLib.idle_add(run)
    done.wait(timeout)
    return box[0]


class Player:
    def __init__(self, on_change=None):
        self.on_change = on_change or (lambda: None)
        self.win = None
        self.view = None
        self.status = {}
        self.want_play = 0              # until when (monotonic) to keep pressing play for a new song
        self._poll = 0

    # ---- the window
    def _ensure(self):
        if self.win is not None:
            return
        base = os.path.join(data_dir(), "web")
        os.makedirs(base, exist_ok=True)
        dm = WebKit2.WebsiteDataManager(base_data_directory=os.path.join(base, "data"),
                                        base_cache_directory=os.path.join(base, "cache"))
        ctx = WebKit2.WebContext.new_with_website_data_manager(dm)
        cm = ctx.get_cookie_manager()
        cm.set_persistent_storage(os.path.join(base, "cookies.sqlite"), WebKit2.CookiePersistentStorage.SQLITE)
        cm.set_accept_policy(WebKit2.CookieAcceptPolicy.NO_THIRD_PARTY)
        # WebKit's default lets pages autoplay only without sound, so YouTube Music would wait for a
        # click; the frame is only ever opened to play music, so it may start with sound
        self.view = WebKit2.WebView(web_context=ctx,
                                    website_policies=WebKit2.WebsitePolicies(autoplay=WebKit2.AutoplayPolicy.ALLOW))
        s = self.view.get_settings()
        s.set_property("media-playback-requires-user-gesture", False)
        s.set_property("enable-media-stream", False)          # no microphone or camera for web pages
        s.set_property("enable-webrtc", False)
        s.set_property("javascript-can-open-windows-automatically", False)
        if os.environ.get("BPSS_ASSISTANT_SILENT_WEB"):
            self.view.set_is_muted(True)          # tests: nothing through the speakers
        self.view.connect("load-changed", self._loaded)
        self.view.connect("script-dialog", self._dialog)
        self.view.connect("permission-request", lambda v, req: (req.deny(), True)[1])
        self.view.connect("create", self._new_window)         # links that open windows open here instead
        self.win = Gtk.Window(title="%s · Music" % APP_NAME)
        self.win.get_style_context().add_class("asst-music")
        self.win.set_icon_name("bpss-assistant")
        self.win.set_wmclass("bpss-assistant-music", APP_NAME)
        self.win.set_default_size(1100, 760)
        self.win.add(self.view)
        self.win.connect("delete-event", self._closing)
        self._poll = GLib.timeout_add(1500, self._refresh)

    def _new_window(self, view, action):
        req = action.get_request()
        if req is not None:
            view.load_uri(req.get_uri())
        return None

    def _closing(self, *a):
        """Closing the window stops the music (the frame is kept for next time)."""
        self.view.load_uri("about:blank")
        self.win.hide()
        self.status = {}
        self.want_play = 0
        self.on_change()
        return True

    def show(self):
        self._ensure()
        if self.view.get_uri() in (None, "", "about:blank"):
            self.view.load_uri(HOME)
        self.win.show_all()
        self.win.present()

    def is_open(self):
        return self.win is not None and self.win.get_visible()

    # ---- songs
    def play_id(self, vid):
        self._ensure()
        self.want_play = GLib.get_monotonic_time() + 30 * 1000000
        self.view.load_uri("https://music.youtube.com/watch?v=" + vid)
        if not self.win.get_visible():
            self.win.show_all()
            self.win.iconify()          # it plays without covering what you're doing; the card shows it
        return True

    def shuffle_artist(self, channel):
        """The artist's page, then its own Shuffle button pressed, as you would (YouTube Music ignores
        a bare link to the shuffle list). Pressed again each second until the page has it, for 20 s."""
        self._ensure()
        self.want_play = 0
        self.view.load_uri("https://music.youtube.com/channel/" + channel)
        if not self.win.get_visible():
            self.win.show_all()
            self.win.iconify()
        deadline = GLib.get_monotonic_time() + 20 * 1000000

        def press():
            if self.view is None or GLib.get_monotonic_time() > deadline:
                return False
            if "/watch" in (self.view.get_uri() or ""):
                return False                    # it's playing the shuffle
            self._js(SHUFFLE_JS)
            return True
        GLib.timeout_add(1000, press)
        return True

    def search(self, query):
        self._ensure()
        self.view.load_uri("https://music.youtube.com/search?q=" + GLib.uri_escape_string(query, None, True))
        self.show()

    def _loaded(self, view, event):
        uri = view.get_uri() or ""
        if event == WebKit2.LoadEvent.COMMITTED and ("consent." in uri or "accounts.google." in uri):
            self.win.deiconify()        # Google's cookie question (first time) or a sign-in: yours to answer
            self.win.present()
        if event == WebKit2.LoadEvent.FINISHED:
            GLib.timeout_add(6000, self._start)        # a backup: the page normally starts itself

    def _dialog(self, view, dialog):
        """YouTube Music asks to confirm leaving a page while music plays; here, a new song or a
        shuffle is always meant to replace the old one, so that question is answered yes. Every
        other page dialog is left to WebKit."""
        if dialog.get_dialog_type() == WebKit2.ScriptDialogType.BEFORE_UNLOAD_CONFIRM:
            dialog.confirm_set_confirmed(True)
            return True
        return False

    def _start(self):
        """YouTube Music waits for a click before it plays a song opened from a link: press play,
        and again while the page is still settling, until it's really playing (or 30 s pass)."""
        if self.view is None or not self.want_play or os.environ.get("BPSS_ASSISTANT_NO_PLAY_PRESS"):
            return False
        if GLib.get_monotonic_time() > self.want_play or "consent." in (self.view.get_uri() or ""):
            return False
        if self.status.get("playing"):
            self.want_play = 0
            return False
        self._js(CONTROL_JS["resume"])
        GLib.timeout_add(1500, self._start)
        return False

    # ---- state and controls
    def _js(self, code, done=None):
        def fin(view, res):
            try:
                v = view.evaluate_javascript_finish(res)
                out = v.to_string() if v is not None and not v.is_undefined() else None
            except GLib.Error:
                out = None
            if done:
                done(out)
        self.view.evaluate_javascript(code, -1, None, None, None, fin)

    def _refresh(self):
        if not self.is_open():
            return True

        def got(out):
            try:
                st = json.loads(out) if out else {}
            except ValueError:
                st = {}
            if st != self.status:
                self.status = st
                self.on_change()
        self._js(STATUS_JS, got)
        return True

    def now(self):
        """{title, artist, playing} of the song in the frame, or None."""
        if not self.is_open() or not self.status.get("has"):
            return None
        return self.status

    def control(self, action):
        """pause / resume / next / previous. True when the frame took it."""
        if not self.is_open() or not self.status.get("has"):
            return False
        def done(out):
            from .hearing import log
            log("music frame:", action, "->", out)
            GLib.timeout_add(400, lambda: (self._refresh(), False)[1])
        self._js(CONTROL_JS[action], done)
        if action == "pause":
            self.want_play = 0                  # you paused it: it stays paused
        if action in ("pause", "resume"):
            self.status = dict(self.status, playing=(action == "resume"))
            self.on_change()
        return True

    def playpause(self):
        return self.control("pause" if (self.status or {}).get("playing") else "resume")

    def playing(self):
        return bool(self.is_open() and self.status.get("playing"))
