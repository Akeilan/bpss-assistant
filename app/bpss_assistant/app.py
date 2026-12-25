"""The Assistant application: one process that listens (a thread), keeps the clock (every second),
speaks (worker threads) and shows the window and the bubble. `bpss-assistant --background` starts
it without a window, as login does; starting it again shows the window."""
import os
import time
import sys
import threading

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402

from . import APP_ID, APP_NAME, appearance, brain, hearing, music, speech, store, theme, users  # noqa: E402

AUTOSTART = """[Desktop Entry]
Type=Application
Name=BPSS Assistant
Comment=Listens for its name: timers, reminders and songs
Exec=bpss-assistant --background
Icon=bpss-assistant
X-GNOME-Autostart-enabled=true
NoDisplay=false
"""


def idle(fn, *a):
    GLib.idle_add(lambda: (fn(*a), False)[1])


class AssistantApp(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        GLib.set_application_name(APP_NAME)
        self.started = False
        self.window = None
        self.bubble = None
        self.ears = None
        self.ears_state = "loading"
        self.level_listeners = {}
        self._paused = None
        self._level_n = 0
        self.css = None
        self.web = None
        self._message_lock = threading.Lock()   # one message at a time
        from .held import Waiting
        self._waiting = Waiting()               # and only a few waiting for their turn

    # ---- start
    def do_startup(self):
        Gtk.Application.do_startup(self)
        self.settings = store.Settings()
        self.items = store.Items()
        self.speaker = speech.Speaker(self.settings)
        self.brain = brain.Brain(self.settings, self.items, self.speaker, on_alert=lambda a, on: idle(self._alert, a, on))
        self.brain.on_tell = self.tell
        self.brain.unjoin_tell = self.unjoin_tell
        self.items.listeners.append(lambda: idle(self._items_changed))
        self._theme()
        appearance.on_change(lambda dark: self._theme())

    def do_command_line(self, cl):
        args = cl.get_arguments()[1:]
        first = not self.started
        if first:
            self.started = True
            self.hold()                         # keeps running with no window open
            self.speaker.warm()
            self.ears = hearing.Ears(self.settings, on_state=self._on_state,
                                     on_request=self._request, on_stopword=lambda w: idle(self._stopword, w),
                                     on_level=self._level)
            self.ears.hint_names = self.message_names
            self.ears.start()
            GLib.timeout_add(1000, self._tick)
            self.bubble = __import__("bpss_assistant.window", fromlist=["Bubble"]).Bubble(self)
            from .player import Player
            self.player = Player(on_change=self._refresh_card)
            music.PLAYER = self.player
            from .card import Card
            self.card = Card(self)
            if self.settings.get("card", True):
                self.card.show_all()
            from .tray import Tray
            self.tray = Tray(self.tray_menu, self.toggle_card)
            hearing.log("tray:", self.tray.kind)
            from . import web
            self.web = web.serve(self, api_only=True)       # other Assistants find it and leave messages
        if not self.settings.get("name"):
            self.present_window()
        elif "--background" not in args:
            if not first or self.tray.kind is None or not self.settings.get("card", True):
                self.present_window()       # started from the menu: the full window
        return 0

    def _tick(self):
        try:
            self.brain.tick()
        except Exception:       # noqa: BLE001 — the clock never stops
            import traceback
            traceback.print_exc()
        return True

    def _theme(self):
        pick = self.settings.get("theme") or "auto"
        dark = appearance.is_dark() if pick == "auto" else pick == "dark"
        from gi.repository import Gdk
        screen = Gdk.Screen.get_default()
        if screen is None:
            return
        if self.css is None:
            self.css = Gtk.CssProvider()
            Gtk.StyleContext.add_provider_for_screen(screen, self.css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 10)
        Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", dark)
        self.css.load_from_data(theme.css(dark).encode())

    # ---- windows
    def present_window(self):
        from .window import MainWindow
        if self.window is None:
            self.window = MainWindow(self)
            self.window.show_all()
            self.window.set_state(self.ears_state)
        self.window.present()
        if not self.settings.get("name"):
            GLib.idle_add(lambda: (self.show_settings(first_run=True), False)[1])

    def show_settings(self, first_run=False):
        """One Settings window at a time, without blocking: the tray, the card and the main window all
        open it, and a second click brings the open one to the front."""
        from .setup import SettingsDialog
        d = getattr(self, "_settings_dialog", None)
        if d is not None:
            d.present()
            return
        d = SettingsDialog(self, parent=self.window if self.window and self.window.get_visible() else None,
                           first_run=first_run)
        self._settings_dialog = d
        d.connect("response", self._settings_done)
        d.present()

    def _settings_done(self, d, resp):
        if resp == Gtk.ResponseType.OK:
            d.apply()
            self._autostart()
            self._theme()
            if self.ears:
                self.ears.restart.set()
        self._settings_dialog = None
        d.destroy()
        if self.window:
            self.window.set_state(self.ears_state)
        if getattr(self, "card", None) is not None:
            self.card.set_visible(bool(self.settings.get("card", True)))
            self._state(self.ears_state)

    def _autostart(self):
        path = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "autostart",
                            "bpss-assistant.desktop")
        if self.settings.get("autostart"):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(AUTOSTART)
        elif os.path.exists(path):
            os.remove(path)

    def mic_name(self):
        """The microphone's own name (looked up once per choice: the card asks every second)."""
        mic = self.settings.get("mic") or ""
        if getattr(self, "_mic_name", (None, None))[0] == mic:
            return self._mic_name[1]
        self._mic_name = (mic, self._mic_lookup(mic))
        return self._mic_name[1]

    def _mic_lookup(self, mic):
        if not mic:
            return "Default microphone"
        for name, desc in hearing.sources():
            if name == mic:
                return desc
        return mic

    def toggle_mute(self, source="?"):
        self.settings.set("muted", not self.settings.get("muted"))
        hearing.log("mute ->", self.settings.get("muted"), "from", source)
        if self.ears:
            self.ears.restart.set()
        self._state(self.ears_state)

    # ---- the card and the tray
    def _refresh_card(self):
        if getattr(self, "card", None) is not None:
            self.card.queue_draw()

    def toggle_card(self):
        show = not self.card.get_visible()
        self.settings.set("card", show)
        if show:
            self.card.show_all()
            self.card.place()
        else:
            self.card.hide()
        self.tray.refresh(muted=self.settings.get("muted"), card=show)

    def card_action(self, action):
        if action == "music-show":
            self.player.show()
        elif action == "playpause":
            self.player.playpause()
        elif action in ("next", "previous"):
            self.player.control(action)

    def tray_menu(self):
        m = Gtk.Menu()

        def item(label, fn, check=None):
            if check is None:
                mi = Gtk.MenuItem(label=label)
            else:
                mi = Gtk.CheckMenuItem(label=label)
                mi.set_active(check)
            # run it once the menu has closed and let go of the mouse: a dialog opened from inside
            # the menu's own click lost its window, and the tray menu stayed stuck "open"
            mi.connect("activate", lambda *_: GLib.timeout_add(120, lambda: (fn(), False)[1]))
            m.append(mi)
        name = (self.settings.get("name") or "").strip()
        head = Gtk.MenuItem(label="%s · %s" % (APP_NAME, name) if name else APP_NAME)
        head.set_sensitive(False)
        m.append(head)
        m.append(Gtk.SeparatorMenuItem())
        item("Show the card", self.toggle_card, check=self.card.get_visible())
        item("Music", self.player.show)
        item("Mute", lambda: self.toggle_mute("tray"), check=bool(self.settings.get("muted")))
        m.append(Gtk.SeparatorMenuItem())
        item("New schedule…", self._new_schedule)
        item("Open window…", self.present_window)
        item("Settings…", self.show_settings)
        m.append(Gtk.SeparatorMenuItem())
        item("Quit (stops listening)", self.quit_all)
        m.show_all()
        return m

    def _new_schedule(self):
        self.present_window()
        self.window.new_schedule()

    def quit_all(self):
        if getattr(self, "card", None) is not None:
            self.card.hide()
        if self.ears:
            self.ears.stop()
        if self.web is not None:
            self.web.shutdown()
        self.brain.stop_alert()
        self.release()
        self.quit()

    # ---- what the listener says (moved onto the main loop)
    def _on_state(self, state):
        """On the listener's thread: when it hears its name, the browser's music pauses at once."""
        if state == "command" and self._paused is None:
            self._paused = music.pause_if_playing()
            if self.ears is not None:
                self.ears.music_was_on = bool(self._paused)
            if self._paused:
                hearing.log("paused", self._paused, "while listening")
        idle(self._state, state)

    def _unpause(self):
        """After the answer: the music goes on, unless the request was about the music."""
        p, self._paused = self._paused, None
        if p and getattr(self.brain, "last_kind", "") not in ("stop", "music", "play", "shuffle", "more_by_artist"):
            music.resume(p)
            hearing.log("resumed", p)

    def _state(self, state):
        if state != "prompt":
            self.ears_state = state
        if self.window:
            self.window.set_state(state)
        self._refresh_card()
        if getattr(self, "tray", None) is not None and state != "prompt":
            name = (self.settings.get("name") or "").strip()
            muted = bool(self.settings.get("muted"))
            self.tray.refresh("%s: %s" % (APP_NAME, "muted" if muted else ("listening for “%s”" % name) if name else "no name yet"),
                              muted, self.card.get_visible())
        if state == "command":
            threading.Thread(target=self.speaker.chime, args=("wake",), daemon=True).start()
            self.bubble.show_listening()
        elif state == "thinking":
            self.bubble.show_listening()

    def _level(self, level):
        for fn in list(self.level_listeners.values()):
            idle(fn, level)

    def add_level_listener(self, fn):
        self._level_n += 1
        self.level_listeners[self._level_n] = fn
        return self._level_n

    def remove_level_listener(self, n):
        self.level_listeners.pop(n, None)

    def _request(self, text, seconds):
        """On the listener's thread: work out the answer and say it."""
        if not text.strip():
            self.brain.last_kind = ""
            self._unpause()
            idle(self.bubble.hide)
            return
        self._answer(text)
        if not self.ears.listen_now:          # it asked something back: the music waits for the answer
            self._unpause()

    def request_typed(self, text):
        threading.Thread(target=self._answer, args=(text, False), daemon=True).start()

    def _answer(self, text, spoken=True):
        try:
            reply, follow = self.brain.handle(text)
        except Exception as e:      # noqa: BLE001
            import traceback
            traceback.print_exc()
            reply, follow = "Sorry, something went wrong: %s" % e, False
        hearing.log("reply %r (asks back: %s)" % (reply, follow))
        idle(self._show_answer, text, reply)
        if reply:
            self.ears.speaking = True
            try:
                self.speaker.ready()
                self.speaker.say(reply)
            except Exception:       # noqa: BLE001
                import traceback
                traceback.print_exc()
            finally:
                # the player returns while the speaker still has the last half-second to play: wait it
                # out, or the listener hears Jeeves's own last words (live: "…a chance of rain")
                time.sleep(0.8)
                self.ears.speaking = False
        if follow and spoken:
            self.ears.listen_now = True

    def _show_answer(self, text, reply):
        self.card.show_heard(text, reply)
        if self.window:
            self.window.show_heard(text, reply)
        self.bubble.show_answer(text, reply)

    def _stopword(self, word):
        if "snooze" in word:
            self.snooze()
        else:
            self.stop_alert()

    # ---- alerts
    def _alert(self, a, on):
        if self.ears:
            self.ears.alerting = on
        if on:
            self.bubble.show_alert(a.text)
        else:
            self.bubble.hide()

    def stop_alert(self):
        self.brain.stop_alert()

    def snooze(self):
        reply = self.brain.snooze()
        if reply:
            self.bubble.show_answer("", reply, 3)
            threading.Thread(target=self.speaker.say, args=(reply,), daemon=True).start()

    def _items_changed(self):
        self._refresh_card()
        if self.window:
            self.window.refresh()

    def _deaf_while_played(self, seconds):
        """A message this one sent is playing on another Assistant; if it's within earshot and the
        message itself has this name in it, this one would wake to it. Its own name is ignored for
        as long as the message plays there."""
        import time as _t
        if self.ears is not None:
            self.ears.deaf_until = _t.time() + seconds
        from .hearing import log as _log
        _log("own name ignored for %.1fs while the message plays" % seconds)

    def message_names(self):
        """Every name a message can go to (Assistants, their users and locations): Whisper is told
        them, so "announce everywhere" isn't heard as "now it's everywhere"."""
        from . import relay
        me = (self.settings.get("name") or "").strip()
        try:
            return [v[0] for v in relay.targets(me, users.names(), users.places(self.settings)).values()]
        except Exception:       # noqa: BLE001
            return []

    def unjoin_tell(self, text):
        """"Telecosa, it's time to go." (tell run into the name): the request with the name as a
        message target, or None."""
        from . import relay
        me = (self.settings.get("name") or "").strip()
        names = [v[0] for v in relay.targets(me, users.names(), users.places(self.settings)).values()]
        return relay.unjoin(text, names)

    def tell(self, rest, announce=False):
        """'tell <name> <message>' (on the listener's thread): the message goes to that Assistant,
        in the speaker's own voice when it was said aloud. The request's audio is wiped 15 seconds
        after the message is sent (held.py)."""
        from . import relay
        from .hearing import RATE
        held = getattr(self.ears, "last_audio", None) if self.ears else None
        words = None
        if held is not None and len(held):
            try:
                words = self.ears.words(held.buf)
            except Exception:       # noqa: BLE001 — without word times the words go as text
                __import__('traceback').print_exc()
        try:
            return relay.tell(rest, (self.settings.get("name") or "").strip(),
                              (held.buf, RATE) if held is not None and len(held) else None, words,
                              on_sent=self._deaf_while_played, mine=users.names(),
                              places=users.places(self.settings), announce=announce)
        finally:
            if held is not None:
                held.done()

    def receive(self, sender, text, wav=None, to=""):
        """A message from another Assistant (web.py, on its own thread): the music pauses, a chime,
        "Message.", then the sender's own recording (or the words, in this Assistant's voice), and
        the music goes on. Who it's from shows on the card and in the window. wav is a held.Held:
        wiped 15 seconds after it has played. The desktop's sound server shares the speaker, so the
        message is taken (True) unless too many are already waiting (False)."""
        if not self._waiting.enter():           # too many already waiting: refused, as busy
            hearing.log("message from %r refused: %d already waiting" % (sender, self._waiting.most))
            if wav is not None:
                wav.done()
            return False

        def play():
            try:
                self._play_message(sender, text, wav, to)
            finally:
                self._waiting.leave()
        threading.Thread(target=play, daemon=True, name="message").start()
        return True

    def _play_message(self, sender, text, wav, to=""):
        with self._message_lock:
            hearing.log("message from %r%s: %r (%s)" % (sender, " for %r" % to if to else "", text,
                                                        "recording %d bytes" % len(wav) if wav else "text"))
            head = "Message%s from %s" % (" for %s" % to if to else "", sender or "another assistant")
            idle(self._show_answer, "", "%s: %s" % (head, text) if text else head)
            paused = music.pause_if_playing()
            if self.ears:
                self.ears.speaking = True
            try:
                self.speaker.ready()
                self.speaker.chime("alert")
                # just "Message.": no sender's name aloud, so it can't wake the Assistant that sent it
                if wav:
                    self.speaker.say("Message.")
                    self.speaker.play_wav(wav.buf)
                else:
                    self.speaker.say("Message. %s" % text)
            except Exception:       # noqa: BLE001
                import traceback
                traceback.print_exc()
            finally:
                if wav is not None:
                    wav.done()                  # played (or failed): wiped 15 s from now
                time.sleep(0.8)
                if self.ears:
                    self.ears.speaking = False
                if paused:
                    music.resume(True)

    def say_with(self, text, voice=None, volume=None, speaker=None):
        s = dict(self.settings)
        if speaker is not None:
            s["speaker"] = speaker
        if voice is not None:
            s["voice"] = voice
        if volume is not None:
            s["volume"] = volume
        threading.Thread(target=speech.Speaker(s).say, args=(text,), daemon=True).start()


def main(argv=None):
    appearance.apply_initial()
    try:
        users.ensure()
    except OSError:
        pass
    return AssistantApp().run(argv if argv is not None else sys.argv)
