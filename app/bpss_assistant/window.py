"""The Assistant's windows: the main window (what's running, what's coming, what it heard last), the
bubble that shows while it listens or while an alert sounds, and the New schedule dialog."""
import datetime as dt

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

from . import APP_NAME, store  # noqa: E402
from . import words as W  # noqa: E402

STATE_TEXT = {
    "off": "Not listening",
    "wake": "Listening for “%s”",
    "command": "Listening…",
    "prompt": "Listening…",
    "thinking": "Thinking…",
    "loading": "Getting ready…",
    "muted": "Muted",
}


def _icon(name, size=Gtk.IconSize.BUTTON):
    return Gtk.Image.new_from_icon_name(name, size)


def _label(text="", cls=None, xalign=0.0, wrap=False):
    lb = Gtk.Label(label=text, xalign=xalign)
    if cls:
        for c in cls.split():
            lb.get_style_context().add_class(c)
    if wrap:
        lb.set_line_wrap(True)
        lb.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    return lb


class MainWindow(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=APP_NAME)
        self.app = app
        self.get_style_context().add_class("asst")
        self.set_default_size(760, 520)
        self.set_icon_name("bpss-assistant")
        hb = Gtk.HeaderBar(title=APP_NAME, show_close_button=True)
        menu = Gtk.Menu()
        for text, fn in (("Settings…", lambda *_: app.show_settings()), ("New schedule…", lambda *_: self.new_schedule()),
                         (None, None), ("Quit BPSS Assistant (stops listening)", lambda *_: app.quit_all())):
            mi = Gtk.SeparatorMenuItem() if text is None else Gtk.MenuItem(label=text)
            if fn:
                mi.connect("activate", fn)
            menu.append(mi)
        menu.show_all()
        mb = Gtk.MenuButton(popup=menu)
        mb.add(_icon("open-menu-symbolic"))
        mb.set_relief(Gtk.ReliefStyle.NONE)
        hb.pack_end(mb)
        self.set_titlebar(hb)
        self.connect("delete-event", lambda *_: self.hide() or True)      # it keeps listening

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.add(box)
        band = Gtk.Box(spacing=12)
        band.get_style_context().add_class("asst-band")
        self.mic = Gtk.Button()
        self.mic.get_style_context().add_class("asst-mic")
        self.mic_img = _icon("audio-input-microphone-symbolic", Gtk.IconSize.LARGE_TOOLBAR)
        self.mic.add(self.mic_img)
        self.mic.set_tooltip_text("Mute or unmute")
        self.mic.set_can_focus(False)          # mute only by a click, never by a stray Space or Enter
        self.mic.connect("clicked", lambda *_: app.toggle_mute("window mic button"))
        band.pack_start(self.mic, False, False, 0)
        tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.state = _label("", "state")
        self.sub = _label("", "dim")
        tb.pack_start(self.state, False, False, 0)
        tb.pack_start(self.sub, False, False, 0)
        band.pack_start(tb, True, True, 0)
        self.mute_btn = Gtk.Button(label="Mute")
        self.mute_btn.get_style_context().add_class("plain")
        self.mute_btn.set_valign(Gtk.Align.CENTER)
        self.mute_btn.set_can_focus(False)
        self.mute_btn.connect("clicked", lambda *_: app.toggle_mute("window Mute button"))
        band.pack_start(self.mute_btn, False, False, 0)
        sb = Gtk.Button(label="Settings")
        sb.get_style_context().add_class("plain")
        sb.set_valign(Gtk.Align.CENTER)
        sb.connect("clicked", lambda *_: app.show_settings())
        band.pack_start(sb, False, False, 0)
        box.pack_start(band, False, False, 0)

        cols = Gtk.Box(spacing=16, homogeneous=True)
        cols.set_border_width(14)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        cols.pack_start(left, True, True, 0)
        cols.pack_start(right, True, True, 0)
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        sw.add(cols)
        box.pack_start(sw, True, True, 0)

        left.pack_start(_label("TIMERS", "head"), False, False, 0)
        self.timers = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        left.pack_start(self.timers, False, False, 0)
        left.pack_start(_label("LAST HEARD", "head"), False, False, 8)
        self.heard = _label("Nothing yet. Say its name, then what you'd like.", "heard", wrap=True)
        self.answer = _label("", "answer", wrap=True)
        left.pack_start(self.heard, False, False, 0)
        left.pack_start(self.answer, False, False, 0)
        left.pack_start(_label("OR TYPE A REQUEST", "head"), False, False, 8)
        self.typed = Gtk.Entry(placeholder_text="Remind me every Tuesday at 7 pm to put the bins out")
        self.typed.connect("activate", self._typed)
        left.pack_start(self.typed, False, False, 0)

        right.pack_start(_label("REMINDERS", "head"), False, False, 0)
        self.reminders = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        right.pack_start(self.reminders, False, False, 0)
        right.pack_start(_label("SCHEDULES", "head"), False, False, 8)
        self.schedules = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        right.pack_start(self.schedules, False, False, 0)
        nb = Gtk.Button()
        nb.get_style_context().add_class("go")
        bb = Gtk.Box(spacing=6)
        bb.pack_start(_icon("list-add-symbolic"), False, False, 0)
        bb.pack_start(Gtk.Label(label="New schedule"), False, False, 0)
        nb.add(bb)
        nb.set_halign(Gtk.Align.START)
        nb.connect("clicked", lambda *_: self.new_schedule())
        right.pack_start(nb, False, False, 4)
        self._timer_labels = {}
        self.refresh()
        GLib.timeout_add(500, self._tick)

    # ---- state
    def set_state(self, state):
        s = self.app.settings
        name = (s.get("name") or "").strip() or "its name"
        if s.get("muted"):
            state = "muted"
        text = STATE_TEXT.get(state, state)
        self.state.set_text(text % name.capitalize() if "%s" in text else text)
        err = self.app.ears.error if self.app.ears else None
        mic = self.app.mic_name()
        self.sub.set_text(err or ("Microphone muted" if s.get("muted") else
                                  "%s · everything stays on this computer" % mic))
        ctx = self.mic.get_style_context()
        for c in ("off", "live"):
            ctx.remove_class(c)
        if state in ("muted", "off"):
            ctx.add_class("off")
        elif state in ("command", "prompt", "thinking"):
            ctx.add_class("live")
        self.mic_img.set_from_icon_name("microphone-sensitivity-muted-symbolic" if s.get("muted")
                                        else "audio-input-microphone-symbolic", Gtk.IconSize.LARGE_TOOLBAR)
        self.mute_btn.set_label("Unmute" if s.get("muted") else "Mute")

    def show_heard(self, heard, answer):
        self.heard.set_text("“%s”" % heard if heard else "")
        self.answer.set_text(answer or "")

    def _typed(self, entry):
        text = entry.get_text().strip()
        if text:
            entry.set_text("")
            self.app.request_typed(text)

    # ---- lists
    def _card(self, icon, what, when, iid, big=None, pill=None):
        row = Gtk.Box(spacing=10)
        row.get_style_context().add_class("card")
        im = _icon(icon, Gtk.IconSize.LARGE_TOOLBAR)
        im.get_style_context().add_class("kind")
        row.pack_start(im, False, False, 0)
        tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        a = _label(what, "what")
        a.set_ellipsize(Pango.EllipsizeMode.END)
        tb.pack_start(a, False, False, 0)
        tb.pack_start(_label(when, "dim"), False, False, 0)
        row.pack_start(tb, True, True, 0)
        if pill:
            p = _label(pill, "pill")
            p.set_valign(Gtk.Align.CENTER)
            row.pack_start(p, False, False, 0)
        if big is not None:
            row.pack_start(big, False, False, 0)
        x = Gtk.Button()
        x.add(_icon("window-close-symbolic"))
        x.get_style_context().add_class("x")
        x.set_tooltip_text("Cancel")
        x.set_valign(Gtk.Align.CENTER)
        x.connect("clicked", lambda *_: self.app.items.remove([iid]))
        row.pack_start(x, False, False, 0)
        return row

    def refresh(self):
        items = self.app.items
        now = dt.datetime.now()
        for box in (self.timers, self.reminders, self.schedules):
            for c in box.get_children():
                box.remove(c)
        self._timer_labels = {}
        timers = items.of("timer")
        for t in timers:
            big = _label("", "big", xalign=1.0)
            self._timer_labels[t["id"]] = (big, t["due"])
            self.timers.pack_start(self._card("alarm-symbolic", (t.get("label") or "Timer").capitalize(),
                                              "of %s" % W.say_duration(t.get("length") or 0), t["id"], big=big), False, False, 0)
        if not timers:
            self.timers.pack_start(_label("No timers. Try “set a timer for 10 minutes”.", "empty", wrap=True), False, False, 0)
        rs = items.of("remind", "every")
        for r in rs:
            when = dt.datetime.fromtimestamp(r["due"])
            label = (r.get("label") or ("Alarm" if r.get("alarm") else "Reminder"))
            label = label[0].upper() + label[1:]
            if r["kind"] == "every":
                desc = "Every %s" % W.say_duration(r["every"])
                if r.get("until"):
                    desc += " until %s" % W.say_time(dt.datetime.fromtimestamp(r["until"]))
                desc += " · next %s" % W.say_time(when, now)
                self.reminders.pack_start(self._card("view-refresh-symbolic", label, desc, r["id"], pill="interval"), False, False, 0)
            else:
                d = W.say_time(when, now)
                if when.date() == now.date():
                    d = "Today " + d
                self.reminders.pack_start(self._card("alarm-symbolic" if r.get("alarm") else "preferences-system-notifications-symbolic",
                                                     label, d[0].upper() + d[1:], r["id"]), False, False, 0)
        if not rs:
            self.reminders.pack_start(_label("No reminders. Try “remind me at 7 pm to take the bins out”.", "empty", wrap=True), False, False, 0)
        ss = items.of("schedule")
        for s in ss:
            label = s.get("label") or "Alarm"
            label = label[0].upper() + label[1:]
            self.schedules.pack_start(self._card("x-office-calendar-symbolic", label, store.describe_rule(s["rule"]), s["id"]), False, False, 0)
        if not ss:
            self.schedules.pack_start(_label("No schedules yet.", "empty"), False, False, 0)
        for box in (self.timers, self.reminders, self.schedules):
            box.show_all()
        self._tick()

    def _tick(self):
        now = dt.datetime.now().timestamp()
        for big, due in self._timer_labels.values():
            left = max(0, int(round(due - now)))
            h, rest = divmod(left, 3600)
            big.set_text(("%d:%02d:%02d" % (h, rest // 60, rest % 60)) if h else ("%02d:%02d" % (rest // 60, rest % 60)))
        return True

    # ---- New schedule
    def new_schedule(self):
        d = ScheduleDialog(self)
        if d.run() == Gtk.ResponseType.OK:
            text, rule = d.result()
            nxt = store.next_scheduled(rule, dt.datetime.now())
            if nxt:
                self.app.items.add("schedule", text or None, nxt.timestamp(), rule=rule, alarm=not text)
        d.destroy()


class ScheduleDialog(Gtk.Dialog):
    def __init__(self, parent):
        super().__init__(title="New schedule", transient_for=parent, modal=True)
        self.get_style_context().add_class("asst-dialog")
        self.set_titlebar(Gtk.HeaderBar(title="New schedule", show_close_button=True, visible=True))
        self.add_button("Cancel", Gtk.ResponseType.CANCEL)
        ok = self.add_button("Add", Gtk.ResponseType.OK)
        ok.get_style_context().add_class("suggested-action")
        self.set_default_response(Gtk.ResponseType.OK)
        g = Gtk.Grid(row_spacing=10, column_spacing=12, margin=14)
        self.get_content_area().add(g)
        g.attach(_label("Remind me to"), 0, 0, 1, 1)
        self.text = Gtk.Entry(placeholder_text="put the bins out", activates_default=True, hexpand=True)
        g.attach(self.text, 1, 0, 2, 1)
        g.attach(_label("At"), 0, 1, 1, 1)
        tb = Gtk.Box(spacing=4)
        self.hour = Gtk.SpinButton.new_with_range(0, 23, 1)
        self.minute = Gtk.SpinButton.new_with_range(0, 59, 5)
        self.hour.set_value(19)
        self.minute.set_value(0)
        self.minute.connect("output", self._two)
        tb.pack_start(self.hour, False, False, 0)
        tb.pack_start(Gtk.Label(label=":"), False, False, 0)
        tb.pack_start(self.minute, False, False, 0)
        tb.pack_start(_label("  (24-hour clock)", "note"), False, False, 0)
        g.attach(tb, 1, 1, 2, 1)
        g.attach(_label("On"), 0, 2, 1, 1)
        self.weekly = Gtk.RadioButton.new_with_label(None, "These days:")
        self.monthly = Gtk.RadioButton.new_with_label_from_widget(self.weekly, "Each month, on day")
        g.attach(self.weekly, 1, 2, 1, 1)
        days = Gtk.Box(spacing=4)
        self.days = []
        for i, n in enumerate(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]):
            c = Gtk.CheckButton(label=n)
            c.set_active(i == dt.datetime.now().weekday())
            days.pack_start(c, False, False, 0)
            self.days.append(c)
        g.attach(days, 2, 2, 1, 1)
        g.attach(self.monthly, 1, 3, 1, 1)
        self.mday = Gtk.SpinButton.new_with_range(1, 31, 1)
        self.mday.set_halign(Gtk.Align.START)
        g.attach(self.mday, 2, 3, 1, 1)
        g.attach(_label("Leave “Remind me to” empty for a plain alarm.", "note"), 1, 4, 2, 1)
        self.show_all()

    def _two(self, spin):
        spin.set_text("%02d" % spin.get_value_as_int())
        return True

    def result(self):
        rule = {"time": [self.hour.get_value_as_int(), self.minute.get_value_as_int()]}
        if self.monthly.get_active():
            rule["monthly"] = self.mday.get_value_as_int()
        else:
            rule["days"] = [i for i, c in enumerate(self.days) if c.get_active()] or list(range(7))
        return self.text.get_text().strip(), rule


class Bubble(Gtk.Window):
    """A small card at the top right of the screen: listening, what it heard, or an alert with
    Stop and Snooze. It never takes the keyboard focus."""

    def __init__(self, app):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.app = app
        self.set_decorated(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_accept_focus(False)
        self.set_focus_on_map(False)
        self.set_type_hint(Gdk.WindowTypeHint.NOTIFICATION)
        self.set_app_paintable(True)
        vis = self.get_screen().get_rgba_visual()
        if vis is not None:
            self.set_visual(vis)
        self.get_style_context().add_class("asst-bubble")
        self.shell = Gtk.Box(spacing=12)
        self.shell.get_style_context().add_class("shell")
        self.shell.set_margin_top(6)
        self.shell.set_margin_bottom(6)
        self.shell.set_margin_start(6)
        self.shell.set_margin_end(6)
        self.add(self.shell)
        self.img = Gtk.Image()
        self.shell.pack_start(self.img, False, False, 0)
        tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.big = _label("", "big")
        self.small = _label("", "dim")
        self.small.set_max_width_chars(42)
        self.small.set_line_wrap(True)
        tb.pack_start(self.big, False, False, 0)
        tb.pack_start(self.small, False, False, 0)
        self.shell.pack_start(tb, True, True, 0)
        self.snooze = Gtk.Button(label="Snooze")
        self.snooze.get_style_context().add_class("plain")
        self.snooze.connect("clicked", lambda *_: app.snooze())
        self.stop = Gtk.Button(label="Stop")
        self.stop.connect("clicked", lambda *_: app.stop_alert())
        self.shell.pack_end(self.stop, False, False, 0)
        self.shell.pack_end(self.snooze, False, False, 0)
        self._hide_id = 0
        self.connect("draw", self._draw)

    def _draw(self, w, cr):
        cr.set_source_rgba(0, 0, 0, 0)
        cr.set_operator(0)          # CLEAR: the corners outside the card stay see-through
        cr.paint()
        cr.set_operator(2)          # OVER
        return False

    def _place(self):
        disp = Gdk.Display.get_default()
        mon = disp.get_primary_monitor() or disp.get_monitor(0)
        geo = mon.get_workarea()
        w, _h = self.get_size()
        self.move(geo.x + geo.width - w - 16, geo.y + 16)

    def show_listening(self, heard=None):
        self._cancel_hide()
        self.shell.get_style_context().remove_class("alert")
        self.img.set_from_icon_name("audio-input-microphone-symbolic", Gtk.IconSize.LARGE_TOOLBAR)
        self.big.set_text("Thinking…" if heard is None and self.app.ears_state == "thinking" else "Listening…")
        self.small.set_text(("“%s”" % heard) if heard else "Go ahead")
        self._show(False)

    def show_answer(self, heard, answer, secs=5):
        self.shell.get_style_context().remove_class("alert")
        self.img.set_from_icon_name("audio-input-microphone-symbolic", Gtk.IconSize.LARGE_TOOLBAR)
        self.big.set_text(answer or "Done")
        self.small.set_text(("“%s”" % heard) if heard else "")
        self._show(False)
        self.hide_later(secs)

    def show_alert(self, text, snoozable=True):
        self._cancel_hide()
        self.shell.get_style_context().add_class("alert")
        self.img.set_from_icon_name("alarm-symbolic", Gtk.IconSize.LARGE_TOOLBAR)
        self.big.set_text(text)
        self.small.set_text("Say “stop” or “snooze”")
        self._show(True, snoozable)

    def _show(self, buttons, snoozable=True):
        self.shell.show_all()
        self.stop.set_visible(buttons)
        self.snooze.set_visible(buttons and snoozable)
        self.resize(1, 1)
        self.show()
        self._place()
        GLib.idle_add(lambda: (self._place(), False)[1])

    def hide_later(self, secs):
        self._cancel_hide()
        self._hide_id = GLib.timeout_add(int(secs * 1000), lambda: (self.hide(), setattr(self, "_hide_id", 0), False)[2])

    def _cancel_hide(self):
        if self._hide_id:
            GLib.source_remove(self._hide_id)
            self._hide_id = 0
