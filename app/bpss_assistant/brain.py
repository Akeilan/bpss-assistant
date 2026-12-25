"""What the assistant does with a request, and the clock that sets things off.

Brain.handle(text) acts on what was said and returns (reply, follow_up): follow_up is True when it
asked a question ("For how long?") and wants to hear the answer without its name being said again.
Brain.tick(now) is called every second: timers, reminders and schedules that are due go off.
Nothing here touches GTK: the app shows what it holds and says what it returns."""
import datetime as dt
import re
import threading
import time

from . import calc, fun, intents, music, store, weather
from . import words as W


class Alert:
    def __init__(self, item, text, repeat):
        self.item = item
        self.text = text
        self.repeat = repeat          # how many times the chime-and-speech goes round
        self.started = time.time()
        self.done = threading.Event()


class Brain:
    def __init__(self, settings, items, speaker, on_alert=None, now=None):
        self.settings = settings
        self.items = items
        self.speaker = speaker
        self.on_alert = on_alert or (lambda alert, on: None)
        self.on_tell = None             # set by the app: passes "tell <name> <message>" on (relay.py)
        self.unjoin_tell = None         # set by the app: "Telecosa, ..." -> "La Casa, ..." or None
        self.now = now or dt.datetime.now
        self.pending = None           # the question it asked: ('timer_length', label) and so on
        self.last_riddle = None       # answer to the most recent riddle asked
        self.last_fun = None          # "joke" or "riddle" for "another one"
        self.alert = None
        self.last = ("", "")          # last heard, last answer

    # ---- requests
    def handle(self, text):
        name = "|".join([self.settings.get("name") or ""] + list(self.settings.get("heard_as") or []))
        now = self.now()
        self.last_kind = "answer"
        if self.pending:
            r = self._answer_pending(text, now)
            if r:
                self.last = (text, r[0])
                return r
        it = intents.parse(text, now, name=name)
        self.last_kind = it["kind"]
        reply, follow = self._do(it, now)
        self.last = (text, reply)
        return reply, follow

    def _answer_pending(self, text, now):
        kind, data = self.pending
        self.pending = None
        t = W.normalise(text)
        if kind == "timer_length":
            d = W.find_duration(t)
            if d:
                return self._timer(d[0], data, now), False
        elif kind == "remind_when":
            it = intents.parse("remind me " + t, now)
            when = it.get("when") if it.get("kind") == "remind" else None
            if when:
                return self._remind(data, when, now), False
        elif kind == "remind_what":
            what = intents._clean_label(intents.re.sub(r"^(?:to|about|that)\s+", "", t))
            if what:
                return self._remind(what, data, now), False
        return None

    def _do(self, it, now):
        k = it["kind"]
        if k == "timer":
            if not it.get("seconds"):
                self.pending = ("timer_length", it.get("label"))
                return "For how long?", True
            return self._timer(it["seconds"], it.get("label"), now), False
        if k == "timer_cancel":
            return self._cancel_timers(it), False
        if k == "timer_left":
            return self._left(it.get("label"), now), False
        if k == "remind":
            if it.get("alarm"):
                if not it.get("when"):
                    self.pending = ("remind_when", None)
                    return "For what time?", True
                self.items.add("remind", None, it["when"].timestamp(), alarm=True)
                return "Alarm set for %s." % W.say_time(it["when"], now), False
            if not it.get("text"):
                self.pending = ("remind_what", it.get("when"))
                return "What should I remind you about?", True
            if not it.get("when"):
                self.pending = ("remind_when", it["text"])
                return "When should I remind you?", True
            return self._remind(it["text"], it["when"], now), False
        if k == "remind_every":
            return self._every(it, now), False
        if k == "schedule":
            r = dict(it["rule"])
            nxt = store.next_scheduled(r, now)
            self.items.add("schedule", it.get("text"), nxt.timestamp(), rule=r, alarm=it.get("text") is None)
            what = (" to %s" % it["text"]) if it.get("text") else ""
            return "OK. %s, I'll remind you%s." % (store.describe_rule(r), what), False
        if k == "dismiss":
            self.pending = None
            if self.alert:
                self.stop_alert()
            return "", False
        if k == "reminder_cancel":
            return self._cancel_reminders(it), False
        if k == "list":
            return self._list(it["what"], now), False
        if k == "play":
            return music.play(it["query"]), False
        if k == "tell":
            if self.on_tell is None:
                return "I can't pass on messages from here.", False
            return self.on_tell(it["rest"]), False
        if k == "announce":
            if self.on_tell is None:
                return "I can't make announcements from here.", False
            return self.on_tell(it["rest"], announce=True), False
        if k == "joke":
            self.last_fun = "joke"
            return fun.joke(), False
        if k == "riddle":
            q, a = fun.riddle()
            self.last_riddle = a
            self.last_fun = "riddle"
            return "%s When you're ready, ask me for the answer." % q, False
        if k == "another":
            if self.last_fun == "joke":
                return fun.joke(), False
            if self.last_fun == "riddle":
                q, a = fun.riddle()
                self.last_riddle = a
                return "%s When you're ready, ask me for the answer." % q, False
        if k == "riddle_answer":
            if not self.last_riddle:
                return "I haven't asked a riddle yet. Try saying: tell me a riddle.", False
            ans = self.last_riddle
            self.last_riddle = None
            right = fun.check_guess(it.get("heard") or "", ans)
            lead = "Spot on! " if right else ""
            return "%sThe answer is: %s." % (lead, ans.rstrip(".")), False
        if k == "thanks":
            return "You're welcome.", False
        if k == "shuffle":
            return music.shuffle(it["artist"], it.get("heard")), False
        if k == "music":
            ok = music.control(it["action"])
            if ok == "stuck":
                return ("There's no song before this one." if it["action"] == "previous"
                        else "I couldn't skip that song."), False
            return ("" if ok else "Nothing's playing that I can control."), False
        if k == "stop":
            if self.alert:
                self.stop_alert()
                return "", False
            if music.control("pause"):
                return "", False
            return "There's nothing to stop.", False
        if k == "snooze":
            if self.alert:
                return self.snooze(it.get("seconds")), False
            return "There's nothing to snooze.", False
        if k in ("math", "units", "money"):
            return calc.answer(it, now), False
        if k == "spell":
            if not it.get("word"):
                return "Which word? Say, for example: how do you spell necessary.", False
            # the word as Whisper wrote it, capitals and all ("New York")
            m = re.search(r"\b%s\b" % r"\W+".join(map(re.escape, it["word"].split())), it.get("heard") or "", re.I)
            shown = m.group(0) if m else it["word"]
            shown = shown[:1].upper() + shown[1:]
            letters = ", space, ".join(", ".join(c.upper() for c in w if c.isalpha()) for w in it["word"].split())
            return "%s is spelled %s." % (shown, letters), False
        if k == "weather":
            return weather.report(self.settings.get("weather_place"), it["day"], now, it.get("hour")), False
        if k == "time":
            return "It's %s." % W.say_time(now), False
        if k == "date":
            return "It's %s." % now.strftime("%A, %B %-d"), False
        if self.on_tell is not None and self.unjoin_tell is not None:
            rest = self.unjoin_tell(it.get("heard") or "")     # "Telecosa, it's time to go."
            if rest:
                return self.on_tell(rest), False
        if self.last_riddle and fun.check_guess(it.get("heard") or "", self.last_riddle):
            ans = self.last_riddle
            self.last_riddle = None
            return "Spot on! The answer is: %s." % ans.rstrip("."), False
        if len(re.findall(r"[a-z]+", (it.get("heard") or "").lower())) >= 3:
            # it heard you clearly enough: it just can't do that (yet)
            return "Sorry, I can't help with that yet. I can do timers, reminders, alarms, music, the weather, spelling, sums, conversions, jokes and riddles.", False
        return "Sorry, I didn't catch that.", False

    def _timer(self, seconds, label, now):
        due = now.timestamp() + seconds
        self.items.add("timer", label, due, length=seconds)
        n = len(self.items.of("timer"))
        what = ("%s timer, " % label.capitalize()) if label else ""
        return "%s%s, starting now.%s" % (what, W.say_duration(seconds), "" if n < 2 else "")

    def _remind(self, text, when, now):
        if when <= now:
            when = now + dt.timedelta(seconds=5)
        self.items.add("remind", text, when.timestamp())
        delta = (when - now).total_seconds()
        if delta < 2 * 3600 and abs(delta - round(delta / 60) * 60) < 1:
            at = "in " + W.say_duration(delta)              # 'in 20 minutes'
        elif when.date() == now.date():
            at = "at " + W.say_time(when)                   # 'at 7 pm'
        else:
            at = W.say_time(when, now)                      # 'tomorrow at 9 am', 'on Tuesday at 6:30 pm'
        return "OK, I'll remind you %s%s." % (at, " to " + text if text else "")

    def _every(self, it, now):
        start = it.get("start") or (now + dt.timedelta(seconds=it["every"]))
        until = it.get("until")
        extra = {"every": it["every"], "until": until.timestamp() if until else None}
        self.items.add("every", it.get("text"), start.timestamp(), **extra)
        what = (" to %s" % it["text"]) if it.get("text") else ""
        end = (", until %s" % W.say_time(until, now)) if until else ""
        return "OK, every %s%s, I'll remind you%s." % (W.say_duration(it["every"]).replace("1 hour", "hour").replace("1 minute", "minute"), end, what)

    def _cancel_timers(self, it):
        timers = self.items.of("timer")
        if not timers:
            return "You don't have any timers."
        if it.get("all"):
            self.items.remove([t["id"] for t in timers])
            return "All %d timers are cancelled." % len(timers) if len(timers) > 1 else "Timer cancelled."
        pick = self._pick_timer(timers, it.get("label"), it.get("seconds"))
        if pick is None:
            if len(timers) > 1:
                return "Which one? You have %s." % self._timer_names(timers)
            pick = timers[0]
        self.items.remove([pick["id"]])
        return "%s cancelled." % self._timer_name(pick).capitalize()

    def _pick_timer(self, timers, label, seconds=None):
        if label:
            for t in timers:
                if t.get("label") and (label in t["label"] or t["label"] in label):
                    return t
        if seconds:
            for t in timers:
                if abs(float(t.get("length") or 0) - seconds) < 1:
                    return t
        return timers[0] if len(timers) == 1 else None

    def _timer_name(self, t):
        return ("the %s timer" % t["label"]) if t.get("label") else ("the %s timer" % W.say_duration(t.get("length") or 0))

    def _timer_names(self, timers):
        n = [self._timer_name(t) for t in timers]
        return ", ".join(n[:-1]) + " and " + n[-1]

    def _left(self, label, now):
        timers = self.items.of("timer")
        if not timers:
            return "You don't have any timers."
        pick = self._pick_timer(timers, label)
        if pick is None:
            return " ".join("%s has %s left." % (self._timer_name(t).capitalize(),
                                                  W.say_duration(t["due"] - now.timestamp())) for t in timers)
        return "%s left on %s." % (W.say_duration(max(0, pick["due"] - now.timestamp())), self._timer_name(pick))

    def _cancel_reminders(self, it):
        rs = self.items.of("remind", "every", "schedule")
        if not rs:
            return "You don't have any reminders."
        if it.get("at"):                        # by time first: 'both of my 5 pm reminders' is two, not all
            return self._cancel_at(rs, it)
        if it.get("all"):
            self.items.remove([r["id"] for r in rs])
            return "All your reminders are cancelled."
        text = (it.get("text") or "").lower()
        hits = [r for r in rs if text and r.get("label") and (text in r["label"].lower() or
                any(w in r["label"].lower().split() for w in text.split() if len(w) > 3))]
        if not hits and not text and self.alert:
            hits = [self.alert.item]
        if not hits:
            return "I couldn't find a reminder about %s." % text if text else "Which reminder?"
        self.items.remove([r["id"] for r in hits])
        return "Cancelled the reminder to %s." % hits[0]["label"] if hits[0].get("label") else "Cancelled."

    def _cancel_at(self, rs, it):
        """Reminders by their time: 'cancel my 5 pm reminder', 'cancel both of my 5 pm reminders'."""
        h, mi, known = it["at"]

        def at_time(r):
            when = dt.datetime.fromtimestamp(r["due"])
            if when.minute != mi:
                return False
            return when.hour == h if known else when.hour % 12 == h % 12
        hits = [r for r in rs if r.get("due") and at_time(r)]
        text = (it.get("text") or "").lower()
        if text:
            hits = [r for r in hits if r.get("label") and (text in r["label"].lower() or
                    any(w in r["label"].lower().split() for w in text.split() if len(w) > 3))]
        if not hits:
            said = W.say_time(dt.datetime(2000, 1, 1, h, mi)) if known else ("%d" % h if not mi else "%d:%02d" % (h, mi))
            return "You don't have a reminder at %s." % said
        say = W.say_time(dt.datetime.fromtimestamp(hits[0]["due"]))
        names = [r.get("label") or "an alarm" for r in hits]
        if len(hits) > 1 and not it.get("all"):
            return "At %s you have %s. Which one, or both?" % (say, " and ".join([", ".join(names[:-1]), names[-1]]))
        self.items.remove([r["id"] for r in hits])
        if len(hits) == 1:
            return "Cancelled your %s reminder to %s." % (say, names[0]) if hits[0].get("label") else \
                "Cancelled your %s alarm." % say
        return "Cancelled your %d reminders at %s: %s." % (len(hits), say, " and ".join([", ".join(names[:-1]), names[-1]]))

    def _list(self, what, now):
        out = []
        if what in ("timers", "all"):
            ts = self.items.of("timer")
            out.append("No timers." if not ts else " ".join("%s, %s left." % (self._timer_name(t).capitalize(),
                       W.say_duration(t["due"] - now.timestamp())) for t in ts))
        if what in ("reminders", "all"):
            rs = self.items.of("remind", "every", "schedule")
            if not rs:
                out.append("No reminders.")
            for r in rs[:6]:
                when = dt.datetime.fromtimestamp(r["due"])
                label = r.get("label") or "an alarm"
                if r["kind"] == "schedule":
                    out.append("%s: %s." % (store.describe_rule(r["rule"]), label))
                elif r["kind"] == "every":
                    out.append("Every %s: %s." % (W.say_duration(r["every"]), label))
                else:
                    out.append("%s: %s." % (W.say_time(when, now).capitalize(), label))
        return " ".join(out)

    # ---- the clock
    def tick(self):
        """Called every second. Starts at most one alert at a time; the rest wait their turn."""
        if self.alert is not None:
            return
        now = self.now()
        ts = now.timestamp()
        due = [i for i in self.items.of("timer", "remind", "every", "schedule", ringing=True) if i["due"] and i["due"] <= ts]
        if not due:
            return
        it = due[0]
        late = ts - it["due"] > 120
        if it["kind"] == "every" and late:
            self._advance(it, now)              # missed rounds of an interval reminder are skipped
            return
        self._fire(it, now, late)

    def _advance(self, it, now):
        ts = now.timestamp()
        if it["kind"] == "every":
            nxt = it["due"]
            while nxt <= ts:
                nxt += it["every"]
            if it.get("until") and nxt > it["until"]:
                self.items.remove([it["id"]])
            else:
                self.items.update(it["id"], due=nxt, ringing=None)
        elif it["kind"] == "schedule":
            n = store.next_scheduled(it["rule"], now)
            self.items.update(it["id"], due=n.timestamp() if n else None, ringing=None)
        else:
            self.items.remove([it["id"]])

    def _fire(self, it, now, late):
        label = it.get("label")
        if it["kind"] == "timer":
            text = ("Your %s timer is done." % label) if label else "Your timer is done."
            if late:
                text = "While the computer was off, " + text[0].lower() + text[1:]
            repeat = 1 if late else 12
        elif it.get("alarm"):
            text, repeat = "It's %s." % W.say_time(now), 12
        else:
            text = ("Reminder: %s." % label) if label else "This is your reminder."
            if late:
                text = "You missed a reminder while the computer was off: %s." % (label or "a reminder")
            repeat = 1 if late else 2
        # It stays in the saved list while it rings (moved on or removed only when it stops, in _end):
        # if the Assistant crashes mid-alert, it goes off again when the Assistant starts.
        self.items.update(it["id"], ringing=now.timestamp())
        a = Alert(it, text, repeat)
        self.alert = a
        self.on_alert(a, True)
        threading.Thread(target=self._sound, args=(a,), daemon=True, name="alert").start()

    def _sound(self, a):
        try:
            for i in range(a.repeat):
                if a.done.is_set():
                    break
                self.speaker.ready()
                self.speaker.chime("alert")
                if a.done.is_set():
                    break
                if i == 0 or a.item.get("kind") != "timer" or i % 4 == 0:
                    self.speaker.say(a.text)
                a.done.wait(2.0 if a.item.get("kind") == "timer" or a.item.get("alarm") else 12.0)
        finally:
            self._end(a)

    def _end(self, a):
        a.done.set()
        if self.alert is a:
            with self.items.lock:
                if any(i["id"] == a.item["id"] for i in self.items.items):   # (not if it was cancelled)
                    self._advance(a.item, self.now())
            self.alert = None
            self.on_alert(a, False)

    def stop_alert(self):
        a = self.alert
        if a:
            a.done.set()
            self.speaker.stop()
            self._end(a)

    def snooze(self, seconds=None):
        a = self.alert
        if not a:
            return ""
        seconds = seconds or 60 * float(self.settings.get("snooze_minutes", 9))
        it = a.item
        label = it.get("label") if it["kind"] != "timer" else ("%s timer" % it["label"] if it.get("label") else "timer")
        # the snoozed one is saved before the ringing one goes, so a crash in between loses neither
        self.items.add("remind", label, self.now().timestamp() + seconds, alarm=bool(it.get("alarm")), snoozed=True)
        self.stop_alert()
        return "Snoozed for %s." % W.say_duration(seconds)
