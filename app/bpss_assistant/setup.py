"""Settings, which are also the first-run setup: the name it answers to (no default: everyone picks
their own, so two assistants in one room each answer only to theirs), teaching it how you say the
name, the microphone, the voice, and starting at login."""
import collections
import os
import re

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk  # noqa: E402

from . import hearing, speech, store, users  # noqa: E402

VOICE_NAMES = speech.VOICE_NAMES


def _label(text, cls=None, wrap=False):
    lb = Gtk.Label(label=text, xalign=0.0)
    if cls:
        lb.get_style_context().add_class(cls)
    if wrap:
        lb.set_line_wrap(True)
        lb.set_max_width_chars(56)
    return lb


def known_words(app, name):
    """The words of the name the listening model doesn't know (it can't listen for those)."""
    model = app.ears.model if app.ears else None
    if model is None:
        return []
    return [w for w in name.lower().split() if model.vosk_model_find_word(w) < 0]


class SettingsDialog(Gtk.Dialog):
    def __init__(self, app, parent=None, first_run=False):
        super().__init__(title="Welcome to BPSS Assistant" if first_run else "BPSS Assistant settings",
                         transient_for=parent, modal=bool(parent))
        self.app = app
        self.first_run = first_run
        self.get_style_context().add_class("asst-dialog")
        self.set_titlebar(Gtk.HeaderBar(title=self.get_title(), show_close_button=not first_run, visible=True))
        self.set_default_size(520, -1)
        self.set_icon_name("bpss-assistant")
        if not first_run:
            self.add_button("Cancel", Gtk.ResponseType.CANCEL)
        ok = self.add_button("Start listening" if first_run else "Save", Gtk.ResponseType.OK)
        ok.get_style_context().add_class("suggested-action")
        self.ok = ok
        s = app.settings
        g = Gtk.Grid(row_spacing=10, column_spacing=12, margin=16)
        self.get_content_area().add(g)
        r = 0
        if first_run:
            g.attach(_label("Give your assistant a name. It listens only for that name, so someone "
                            "else's assistant in the same room, with a different name, won't answer to yours.",
                            "note", wrap=True), 0, r, 3, 1)
            r += 1
        g.attach(_label("Name"), 0, r, 1, 1)
        self.name = Gtk.Entry(text=s.get("name") or "", placeholder_text="Solara, Jarvis, Nova, Marigold…",
                              activates_default=True, hexpand=True)
        self.name.connect("changed", self._name_changed)
        g.attach(self.name, 1, r, 1, 1)
        self.teach_btn = Gtk.Button(label="Teach it my name…")
        self.teach_btn.connect("clicked", self._teach)
        g.attach(self.teach_btn, 2, r, 1, 1)
        r += 1
        self.name_note = _label("", "note", wrap=True)
        g.attach(self.name_note, 1, r, 2, 1)
        r += 1

        g.attach(_label("Microphone"), 0, r, 1, 1)
        self.mic = Gtk.ComboBoxText(hexpand=True)
        self.mic.append("", "The system's default")
        for name, desc in hearing.sources():
            self.mic.append(name, desc)
        if not self.mic.set_active_id(s.get("mic") or ""):
            self.mic.set_active(0)
        g.attach(self.mic, 1, r, 2, 1)
        r += 1
        self.level = Gtk.LevelBar(min_value=0, max_value=1)
        self.level.get_style_context().add_class("level")
        g.attach(_label("Level", "note"), 0, r, 1, 1)
        g.attach(self.level, 1, r, 2, 1)
        r += 1

        g.attach(_label("Speaker"), 0, r, 1, 1)
        self.speaker = Gtk.ComboBoxText(hexpand=True)
        self.speaker.append("", "The system's default")
        for name, desc in hearing.sinks():
            self.speaker.append(name, desc)
        if not self.speaker.set_active_id(s.get("speaker") or ""):
            self.speaker.set_active(0)
        g.attach(self.speaker, 1, r, 2, 1)
        r += 1
        g.attach(_label("Voice"), 0, r, 1, 1)
        self.voice = Gtk.ComboBoxText()
        # named voices whose model is installed (a many-reader model offers only its chosen readers),
        # then any other single-voice model under its own name
        for v in speech.voice_choices():
            self.voice.append(v, VOICE_NAMES.get(v, v))
        self.voice.append("", "Robot (espeak-ng)")
        if not self.voice.set_active_id(s.get("voice") or ""):
            self.voice.set_active(0)
        vb = Gtk.Box(spacing=8)
        vb.pack_start(self.voice, True, True, 0)
        tb = Gtk.Button(label="Try it")
        tb.connect("clicked", self._try)
        vb.pack_start(tb, False, False, 0)
        g.attach(vb, 1, r, 2, 1)
        r += 1
        g.attach(_label("Volume"), 0, r, 1, 1)
        self.volume = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0.1, 1.5, 0.05)
        self.volume.set_value(float(s.get("volume", store.DEFAULT_VOLUME)))
        self.volume.set_draw_value(False)
        g.attach(self.volume, 1, r, 2, 1)
        r += 1
        g.attach(_label("Wakes up"), 0, r, 1, 1)
        sens = Gtk.Box(spacing=8)
        sens.pack_start(_label("easily", "note"), False, False, 0)
        self.sens = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0.5, 0.95, 0.05)
        self.sens.set_value(float(s.get("sensitivity", 0.75)))
        self.sens.set_draw_value(False)
        sens.pack_start(self.sens, True, True, 0)
        sens.pack_start(_label("only when sure", "note"), False, False, 0)
        g.attach(sens, 1, r, 2, 1)
        r += 1
        g.attach(_label("Who it's for"), 0, r, 1, 1)
        self.users = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False)
        self.users.get_buffer().set_text(users.to_text(users.load()).replace(",", ", ").rstrip("\n"))
        uw = Gtk.ScrolledWindow(min_content_height=64)
        uw.set_shadow_type(Gtk.ShadowType.IN)
        uw.add(self.users)
        ub = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        ub.pack_start(uw, False, False, 0)
        ub.pack_start(_label("One person a line, each name they go by after a comma: Ron, Dad. "
                             "“Tell Dad …” on another Assistant comes here.", "note", wrap=True), False, False, 0)
        g.attach(ub, 1, r, 2, 1)
        r += 1
        g.attach(_label("Locations"), 0, r, 1, 1)
        self.locations = Gtk.Entry(text=", ".join(users.places(s)), placeholder_text="Lara's room, Kids' rooms",
                                   hexpand=True)
        g.attach(self.locations, 1, r, 2, 1)
        r += 1
        g.attach(_label("Snooze for"), 0, r, 1, 1)
        sb = Gtk.Box(spacing=6)
        self.snooze = Gtk.SpinButton.new_with_range(1, 60, 1)
        self.snooze.set_value(int(s.get("snooze_minutes", 9)))
        sb.pack_start(self.snooze, False, False, 0)
        sb.pack_start(_label("minutes"), False, False, 0)
        g.attach(sb, 1, r, 2, 1)
        r += 1
        self.chime = Gtk.CheckButton(label="Chime when it starts and stops listening")
        self.chime.set_active(bool(s.get("chime", True)))
        g.attach(self.chime, 1, r, 2, 1)
        r += 1
        self.card = Gtk.CheckButton(label="Show the card in the top-left corner of the main screen")
        self.card.set_active(bool(s.get("card", True)))
        g.attach(self.card, 1, r, 2, 1)
        r += 1
        self.autostart = Gtk.CheckButton(label="Start when I log in, and keep listening with the window closed")
        self.autostart.set_active(bool(s.get("autostart", True)))
        g.attach(self.autostart, 1, r, 2, 1)
        r += 1
        g.attach(_label("Weather for"), 0, r, 1, 1)
        place = s.get("weather_place") or None
        self.place = place
        self.town = Gtk.Entry(text=(place or {}).get("short", ""), placeholder_text="Your town", hexpand=True)
        self.town.connect("activate", self._find_town)
        self.town.connect("changed", self._town_edited)
        g.attach(self.town, 1, r, 1, 1)
        fb = Gtk.Button(label="Find")
        fb.connect("clicked", self._find_town)
        g.attach(fb, 2, r, 1, 1)
        r += 1
        self.towns = Gtk.ComboBoxText()
        self.towns.connect("changed", self._town_picked)
        self.town_note = _label(("%s." % place["name"]) if place else "Type your town and click Find. "
                                "Weather comes from Open-Meteo.", "note", wrap=True)
        tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        tb.pack_start(self.towns, False, False, 0)
        tb.pack_start(self.town_note, False, False, 0)
        g.attach(tb, 1, r, 2, 1)
        self._town_results = []
        r += 1
        g.attach(_label("Look"), 0, r, 1, 1)
        self.theme = Gtk.ComboBoxText()
        for k, v in (("auto", "As the desktop is set"), ("light", "Light"), ("dark", "Dark")):
            self.theme.append(k, v)
        self.theme.set_active_id(s.get("theme") or "auto")
        g.attach(self.theme, 1, r, 1, 1)
        r += 1
        g.attach(_label("What it hears is understood on this computer and never kept. Only a message you ask it to "
                        "pass on leaves it, to the other Assistant on your home network, and both wipe it 15 seconds "
                        "after use. Only song searches, the weather for your town and exchange rates go online.",
                        "note", wrap=True), 0, r, 3, 1)
        self.heard_as = list(s.get("heard_as") or [])
        self._name_changed()
        self._lvl = app.add_level_listener(self._on_level)
        self.connect("destroy", lambda *_: app.remove_level_listener(self._lvl))
        self.show_all()
        self.towns.set_visible(False)        # shown when a search finds more than one town

    # ---- the weather's town
    def _find_town(self, *a):
        from . import weather
        name = self.town.get_text().strip()
        if not name:
            return
        self.town_note.set_text("Looking for %s…" % name)

        def look():
            try:
                found = weather.find_places(name)
                err = None
            except Exception as e:      # noqa: BLE001
                found, err = [], e
            GLib.idle_add(self._towns_found, name, found, err)
        import threading
        threading.Thread(target=look, daemon=True).start()

    def _towns_found(self, name, found, err):
        self._town_results = found
        self.towns.remove_all()
        if err is not None:
            self.town_note.set_text("Couldn't reach the weather service.")
        elif not found:
            self.town_note.set_text("No town called “%s” found." % name)
        else:
            for i, p in enumerate(found):
                self.towns.append(str(i), p["name"])
            self.towns.set_active(0)
            self.towns.set_visible(len(found) > 1)
        return False

    def _town_picked(self, combo):
        i = combo.get_active()
        if 0 <= i < len(self._town_results):
            self.place = self._town_results[i]
            self.town_note.set_text("%s." % self.place["name"])

    def _town_edited(self, entry):
        if not entry.get_text().strip():
            self.place = None
            self.town_note.set_text("No town: weather is off.")

    def _on_level(self, level):
        self.level.set_value(min(1.0, level / 4000.0))

    def _name_changed(self, *a):
        name = self.name.get_text().strip()
        if self.heard_as and name.lower() != (self.app.settings.get("name") or "").lower():
            self.heard_as = []
        self.ok.set_sensitive(bool(re.search(r"[A-Za-z]", name)))
        if not name:
            self.name_note.set_text("")
            return
        missing = known_words(self.app, name)
        if self.heard_as:
            self.name_note.set_text("Taught: it hears your name as “%s”." % " / ".join(self.heard_as))
        elif missing:
            self.name_note.set_text("“%s” isn't a word it knows. Use “Teach it my name” so it learns how "
                                    "your name sounds to it." % " ".join(missing))
        elif len(name.split()) == 1 and len(name) <= 3:
            self.name_note.set_text("Short names wake it by mistake more often. Two or three syllables work best.")
        else:
            self.name_note.set_text("It knows this name.")

    def _try(self, *a):
        v = self.voice.get_active_id()
        self.app.say_with("Hi, I'm %s. Your pasta timer is done." % (self.name.get_text().strip() or "your assistant"),
                          voice=v, volume=self.volume.get_value(), speaker=self.speaker.get_active_id() or "")

    # ---- teaching the name
    def _teach(self, *a):
        name = self.name.get_text().strip()
        if not name:
            return
        d = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.INFO,
                              buttons=Gtk.ButtonsType.CANCEL, text="Say “%s” three times" % name)
        d.get_style_context().add_class("asst-dialog")
        d.format_secondary_text("Leave a short pause after each. It listens for 10 seconds; nothing is recorded.")
        bar = Gtk.ProgressBar()
        d.get_message_area().pack_start(bar, False, False, 6)
        bar.show()
        heard = []
        self.app.ears.teach = heard
        self.app.ears.restart.set()
        t0 = GLib.get_monotonic_time()

        def step():
            frac = (GLib.get_monotonic_time() - t0) / 10e6
            bar.set_fraction(min(1.0, frac))
            if frac >= 1.0:
                d.response(Gtk.ResponseType.OK)
                return False
            return True
        GLib.timeout_add(100, step)
        resp = d.run()
        d.destroy()
        self.app.ears.teach = None
        self.app.ears.restart.set()
        if resp != Gtk.ResponseType.OK:
            return
        best = self._best(heard, name)
        if best:
            self.heard_as = best
            self._name_changed()
        else:
            self.name_note.set_text("It didn't hear anything clearly. Try again a little closer to the microphone.")

    @staticmethod
    def _best(heard, name):
        """The ways it heard the name that came up most, cleaned of stray words."""
        phrases = []
        for h in heard:
            words = h.split()
            if 1 <= len(words) <= 4:
                phrases.append(" ".join(words))
        if not phrases:
            return []
        common = collections.Counter(phrases).most_common(2)
        out = [p for p, n in common if n >= 2 or len(common) == 1 or p == common[0][0]]
        out = [p for p in out if p != name.lower()]
        return out[:2] if out else ([name.lower()] if phrases else [])

    def apply(self):
        s = self.app.settings
        s.update(name=self.name.get_text().strip(), heard_as=self.heard_as, mic=self.mic.get_active_id() or "",
                 speaker=self.speaker.get_active_id() or "",
                 voice=self.voice.get_active_id() or "", volume=round(self.volume.get_value(), 2),
                 sensitivity=round(self.sens.get_value(), 2), snooze_minutes=self.snooze.get_value_as_int(),
                 chime=self.chime.get_active(), autostart=self.autostart.get_active(), card=self.card.get_active(),
                 theme=self.theme.get_active_id() or "auto", weather_place=self.place,
                 locations=users.parse_places(self.locations.get_text()))
        s.save()
        b = self.users.get_buffer()
        users.save(users.parse(b.get_text(b.get_start_iter(), b.get_end_iter(), False)))
