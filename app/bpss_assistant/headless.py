"""BPSS Assistant without a screen, for a Kodi box: `bpss-assistant --headless`. The same listening,
answers, timers, reminders, alarms, sums, spelling, conversions and weather as on the desktop; no
window, card or tray. Songs play through Kodi (kodi.py), and whatever Kodi is playing pauses while
the Assistant listens, speaks, or sounds an alert. It is set up from any browser on the home
network (web.py).

Settings and the list live where BPSS_ASSISTANT_CONFIG and BPSS_ASSISTANT_DATA point (in the
container: /data). Microphone and speaker are ALSA device names."""
import os
import signal
import sys
import threading
import time
import traceback

from . import VERSION, brain, hearing, music, speech, store, users
from .hearing import log


class Headless:
    def __init__(self):
        self.settings = store.Settings()
        self.items = store.Items()
        self.speaker = speech.Speaker(self.settings)
        self.brain = brain.Brain(self.settings, self.items, self.speaker, on_alert=self._alert)
        self.brain.on_tell = self.tell
        self.brain.unjoin_tell = self.unjoin_tell
        self.ears = None
        self.ears_state = "loading"
        self.heard = []                 # the last few (time, heard, answer), newest first, for the web page
        self.alert_text = ""
        self._paused = None
        self._alert_paused = False
        self.quit = threading.Event()
        self._message_lock = threading.Lock()   # one message at a time
        from .kodi import KodiMusic
        music.BACKEND = KodiMusic()

    # ---- start and stop
    def run(self, port=None):
        log("BPSS Assistant %s, headless" % VERSION)
        users.ensure()
        self.speaker.warm()
        self.ears = hearing.Ears(self.settings, on_state=self._on_state, on_request=self._request,
                                 on_stopword=self._stopword)
        self.ears.start()
        from . import web
        self.web = web.serve(self, port)
        threading.Thread(target=self._clock, daemon=True, name="clock").start()
        signal.signal(signal.SIGTERM, lambda *_: self.quit.set())
        signal.signal(signal.SIGINT, lambda *_: self.quit.set())
        self.quit.wait()
        log("stopping")
        self.ears.stop()
        self.brain.stop_alert()
        self.web.shutdown()
        return 0

    def _clock(self):
        while not self.quit.is_set():
            try:
                self.brain.tick()
            except Exception:       # noqa: BLE001 — the clock never stops
                traceback.print_exc()
            self.quit.wait(1.0)

    def settings_changed(self):
        """After the web page saves: the listener starts again with the new name, mic or mute."""
        if self.ears:
            self.ears.restart.set()

    # ---- what the listener says (on its thread)
    def _on_state(self, state):
        if state == "command" and self._paused is None:
            self._paused = music.pause_if_playing()
            if self.ears is not None:
                self.ears.music_was_on = bool(self._paused)
            if self._paused:
                log("paused Kodi while listening")
        if state != "prompt":
            self.ears_state = state
        if state == "command":
            threading.Thread(target=self.speaker.chime, args=("wake",), daemon=True).start()

    def _unpause(self):
        p, self._paused = self._paused, None
        if p and getattr(self.brain, "last_kind", "") not in ("stop", "music", "play", "shuffle"):
            music.resume(p)
            log("resumed Kodi")

    def _request(self, text, seconds):
        if not text.strip():
            self.brain.last_kind = ""
            self._unpause()
            return
        self.answer(text)
        if not self.ears.listen_now:
            self._unpause()

    def answer(self, text, spoken=True):
        try:
            reply, follow = self.brain.handle(text)
        except Exception as e:      # noqa: BLE001
            traceback.print_exc()
            reply, follow = "Sorry, something went wrong: %s" % e, False
        log("reply %r (asks back: %s)" % (reply, follow))
        self.heard.insert(0, (time.time(), text, reply))
        del self.heard[8:]
        if reply:
            self.ears.speaking = True
            try:
                self.speaker.ready()
                self.speaker.say(reply)
            except Exception:       # noqa: BLE001
                traceback.print_exc()
            finally:
                time.sleep(0.8)         # the device still has the last half-second to play
                self.ears.speaking = False
        if follow and spoken:
            self.ears.listen_now = True
        return reply

    def _stopword(self, word):
        if "snooze" in word:
            reply = self.brain.snooze()
            if reply:
                threading.Thread(target=self.speaker.say, args=(reply,), daemon=True).start()
        else:
            self.brain.stop_alert()

    # ---- alerts: Kodi pauses while one sounds
    def _alert(self, a, on):
        if self.ears:
            self.ears.alerting = on
        self.alert_text = a.text if on else ""
        if on:
            self._alert_paused = music.pause_if_playing()
        elif self._alert_paused:
            self._alert_paused = False
            music.resume(True)

    def _deaf_while_played(self, seconds):
        """The other Assistant says "Message from <this name>" aloud: if it's within earshot, this
        one would wake to it. Its own name is ignored for as long as the message plays there."""
        import time as _t
        if self.ears is not None:
            self.ears.deaf_until = _t.time() + seconds
        from .hearing import log as _log
        _log("own name ignored for %.1fs while the message plays" % seconds)

    def unjoin_tell(self, text):
        """"Telecosa, it's time to go." (tell run into the name): the request with the name as a
        message target, or None."""
        from . import relay
        me = (self.settings.get("name") or "").strip()
        names = [v[0] for v in relay.targets(me, users.names(), users.places(self.settings)).values()]
        return relay.unjoin(text, names)

    def tell(self, rest):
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
                traceback.print_exc()
        try:
            return relay.tell(rest, (self.settings.get("name") or "").strip(),
                              (held.buf, RATE) if held is not None and len(held) else None, words,
                              on_sent=self._deaf_while_played, mine=users.names(),
                              places=users.places(self.settings))
        finally:
            if held is not None:
                held.done()

    def receive(self, sender, text, wav=None, to=""):
        """A message from another Assistant: Kodi pauses, a chime, "Message from <sender>", then the
        sender's own recording (or the words, in this Assistant's voice), and Kodi goes on. wav is a
        held.Held: wiped 15 seconds after it has played. to: the person or place it's for, when the
        sender named one ("Message for Dad from Jeeves.")."""
        threading.Thread(target=self._play_message, args=(sender, text, wav, to), daemon=True, name="message").start()

    def _play_message(self, sender, text, wav, to=""):
        with self._message_lock:
            log("message from %r%s: %r (%s)" % (sender, " for %r" % to if to else "", text,
                                                 "recording %d bytes" % len(wav) if wav else "text"))
            head = "Message%s from %s" % (" for %s" % to if to else "", sender or "another assistant")
            self.heard.insert(0, (time.time(), head, text))
            del self.heard[8:]
            paused = music.pause_if_playing()
            if self.ears:
                self.ears.speaking = True
            try:
                self.speaker.ready()
                self.speaker.chime("alert")
                intro = ("%s." % head) if sender else ("A message for %s." % to if to else "A message.")
                if wav:
                    self.speaker.say(intro)
                    self.speaker.play_wav(wav.buf)
                else:
                    self.speaker.say("%s %s" % (intro, text))
            except Exception:       # noqa: BLE001
                traceback.print_exc()
            finally:
                if wav is not None:
                    wav.done()                  # played (or failed): wiped 15 s from now
                time.sleep(0.8)
                if self.ears:
                    self.ears.speaking = False
                if paused:
                    music.resume(True)

    def say_test(self, text):
        threading.Thread(target=self.speaker.say, args=(text,), daemon=True).start()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    port = None
    if "--port" in argv:
        port = int(argv[argv.index("--port") + 1])
    return Headless().run(port)
