"""The desk card: BPSS Assistant at a glance, in the top-left corner of the main screen, the same size
and shape as the desktop's stats HUD in the top-right (Solarpunk Destiny's conky card: 408 x 307,
24 px in from the corner), and in the same look: night-purple glass with a thin neon rim,
DejaVu Sans Mono, gold, cyan, green and pink. It sits on the desktop, below the windows.

It shows what it's listening for, the running timers, the next reminders, the song playing (with
back / play-pause / next) and the last thing it heard. Click the song to show the music frame;
right-click anywhere for the same menu as the tray icon; double-click to open the full window."""
import datetime as dt
import math

import cairo
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango, PangoCairo  # noqa: E402

from . import store  # noqa: E402
from . import words as W  # noqa: E402

WIDTH, HEIGHT, GAP, PAD = 408, 307, 24, 16


def main_monitor(disp=None):
    """The main screen: the primary one, else the one furthest top-left. Not GDK's monitor 0: when
    the screens wake from the screensaver X detects them again and that list can come back in
    another order, which put the card on the second screen while the HUD stayed on the first."""
    disp = disp or Gdk.Display.get_default()
    mon = disp.get_primary_monitor()
    if mon is not None:
        return mon
    mons = [disp.get_monitor(i) for i in range(disp.get_n_monitors())]
    mons = [m for m in mons if m is not None]
    if not mons:
        return None
    return min(mons, key=lambda m: (m.get_geometry().x, m.get_geometry().y))

# the HUD's colours (hud.conf): default d1ccf6, gold ffd966, cyan 5fe3ff, green 39ff14, pink ff5a7a, dim 8f86b8
FG = (0xd1 / 255, 0xcc / 255, 0xf6 / 255)
GOLD = (1.0, 0xd9 / 255, 0x66 / 255)
CYAN = (0x5f / 255, 0xe3 / 255, 1.0)
GREEN = (0x39 / 255, 1.0, 0x14 / 255)
PINK = (1.0, 0x5a / 255, 0x7a / 255)
DIM = (0x8f / 255, 0x86 / 255, 0xb8 / 255)
MONO = "DejaVu Sans Mono"


def _rounded(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def glass(cr, w, h):
    """The HUD's card, as hud.lua draws it."""
    _rounded(cr, 1.5, 1.5, w - 3, h - 3, 12)
    g = cairo.LinearGradient(0, 0, 0, h)
    g.add_color_stop_rgba(0, 0.17, 0.14, 0.38, 0.72)
    g.add_color_stop_rgba(1, 0.11, 0.09, 0.24, 0.66)
    cr.set_source(g)
    cr.fill_preserve()
    rim = cairo.LinearGradient(0, 0, w, 0)
    rim.add_color_stop_rgba(0, 0.24, 0.91, 1.0, 0.85)
    rim.add_color_stop_rgba(1, 0.54, 0.36, 1.0, 0.85)
    cr.set_source(rim)
    cr.set_line_width(1.5)
    cr.stroke()


class Pen:
    """Text in the HUD's way: a line at a time, left and right aligned parts."""

    def __init__(self, cr, w):
        self.cr, self.w, self.y = cr, w, PAD
        self.layout = PangoCairo.create_layout(cr)
        self.hits = []          # (x0, y0, x1, y1, action) for clicks

    def font(self, size=10, bold=True):
        fd = Pango.FontDescription.from_string("%s %s %d" % (MONO, "Bold" if bold else "", size))
        self.layout.set_font_description(fd)

    def text(self, x, s, colour, right=False, maxw=None, size=10, lines=1):
        """One line, cut short with … past maxw; or, with lines > 1, wrapped at word breaks over up to
        that many lines (the last one cut short if it still doesn't fit)."""
        self.font(size)
        self.layout.set_text(s, -1)
        self.layout.set_width(-1 if maxw is None else int(maxw * Pango.SCALE))
        self.layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        self.layout.set_height(-max(1, lines))
        self.layout.set_ellipsize(Pango.EllipsizeMode.END if maxw else Pango.EllipsizeMode.NONE)
        tw, th = self.layout.get_pixel_size()
        if right:
            x = x - tw
        self.cr.move_to(x, self.y)
        self.cr.set_source_rgb(*colour)
        PangoCairo.show_layout(self.cr, self.layout)
        return x, tw, th

    def hr(self):
        self.y += 5
        self.cr.set_source_rgba(*DIM, 0.9)
        self.cr.set_line_width(1)
        self.cr.move_to(PAD, self.y + 0.5)
        self.cr.line_to(self.w - PAD, self.y + 0.5)
        self.cr.stroke()
        self.y += 7

    def bar(self, x1, width, frac, colour=CYAN):
        y = self.y + 5
        self.cr.set_source_rgba(*colour, 0.25)
        self.cr.rectangle(x1 - width, y, width, 7)
        self.cr.fill()
        self.cr.set_source_rgb(*colour)
        self.cr.rectangle(x1 - width, y, max(0.0, min(1.0, frac)) * width, 7)
        self.cr.fill()

    def nl(self, h=19):
        self.y += h


LINE = 17          # one wrapped line of 10 pt DejaVu Sans Mono Bold, in pixels


def draw(cr, w, h, s):
    """The card from a snapshot s (see Card.snapshot), so tests can draw it without a window."""
    cr.set_operator(cairo.OPERATOR_SOURCE)
    cr.set_source_rgba(0, 0, 0, 0)
    cr.paint()
    cr.set_operator(cairo.OPERATOR_OVER)
    glass(cr, w, h)
    p = Pen(cr, w)
    R = w - PAD
    now = s["now"]

    # the name, big and gold like the HUD's clock; what it's doing, on the right
    p.text(PAD, s["name"] or "No name yet", GOLD, size=17)
    state, colour = {
        "wake": ("● LISTENING", GREEN), "command": ("▲ HEARING YOU", CYAN), "prompt": ("▲ HEARING YOU", CYAN),
        "thinking": ("◆ THINKING", GOLD), "muted": ("○ MUTED", PINK), "off": ("○ NOT LISTENING", PINK),
        "loading": ("… GETTING READY", DIM),
    }.get(s["state"], (s["state"].upper(), FG))
    p.y += 6
    p.text(R, state, colour, right=True)
    p.y -= 6
    p.nl(27)
    p.text(PAD, s["mic"], DIM, maxw=230)
    p.text(R, now.strftime("%H:%M"), DIM, right=True)
    p.nl()
    p.hr()

    # timers, as the HUD shows CPU: label, value, bar
    timers = s["timers"][:2]
    if not timers:
        p.text(PAD, "Timers", CYAN)
        p.text(PAD + 72, "none", DIM)
        p.nl()
    for t in timers:
        left = max(0, int(round(t["due"] - now.timestamp())))
        hh, rest = divmod(left, 3600)
        clock = ("%d:%02d:%02d" % (hh, rest // 60, rest % 60)) if hh else ("%02d:%02d" % (rest // 60, rest % 60))
        p.text(PAD, "Timer", CYAN)
        p.text(PAD + 72, (t.get("label") or W.say_duration(t.get("length") or 0)).capitalize(), FG, maxw=120)
        p.text(R - 140, clock, GOLD if left > 60 else PINK, right=True)
        p.bar(R, 120, left / max(1.0, float(t.get("length") or left or 1)))
        p.nl()
    if len(s["timers"]) > 2:
        p.text(PAD + 72, "+ %d more" % (len(s["timers"]) - 2), DIM)
        p.nl()
    p.hr()

    # what's coming: reminders, intervals and schedules, soonest first
    nxt = s["coming"][:3]
    if not nxt:
        p.text(PAD, "Next", CYAN)
        p.text(PAD + 72, "no reminders", DIM)
        p.nl()
    for r in nxt:
        when = dt.datetime.fromtimestamp(r["due"])
        if when.date() == now.date():
            stamp = when.strftime("%H:%M")
        elif (when.date() - now.date()).days < 7:
            stamp = when.strftime("%a %H:%M")
        else:
            stamp = when.strftime("%d %b")
        p.text(PAD, stamp, CYAN)
        label = r.get("label") or ("Alarm" if r.get("alarm") else "Reminder")
        p.text(PAD + 90, label[0].upper() + label[1:], FG, maxw=R - PAD - 90 - 64)
        tag = {"every": "every %s" % W.say_duration(r.get("every") or 0).replace(" minutes", "m").replace(" hours", "h")
               .replace(" hour", "h").replace(" minute", "m"),
               "schedule": "weekly" if r.get("rule", {}).get("days") else "monthly"}.get(r["kind"], "")
        if tag:
            p.text(R, tag, DIM, right=True)
        p.nl()
    p.hr()

    # the song, with back / play-pause / next
    m = s["music"]
    p.text(PAD, "♪", GREEN)
    if m and (m.get("title") or m.get("ad")):
        title = "Advert" if m.get("ad") else m["title"] + ((" · " + m["artist"]) if m.get("artist") else "")
        p.text(PAD + 20, title, FG, maxw=R - PAD - 20 - 84)
        p.hits.append((PAD, p.y - 2, R - 84, p.y + 16, "music-show"))
        x = R
        for glyph, action in (("⏭", "next"), ("⏸" if m.get("playing") else "▶", "playpause"), ("⏮", "previous")):
            x0, tw, _h = p.text(x, glyph, CYAN, right=True, size=12)
            p.hits.append((x0 - 4, p.y - 3, x0 + tw + 4, p.y + 18, action))
            x = x0 - 14
    else:
        p.text(PAD + 20, "Say “%s, play …”" % (s["name"] or "…"), DIM, maxw=R - PAD - 20)
    p.nl()
    p.hr()

    # the last thing it heard, and its answer: wrapped over the room left at the bottom of the card
    if s["heard"]:
        room = max(2, int((h - PAD - 2 - p.y) // LINE))
        asked = 2 if room >= 6 else 1        # the answer matters more: the request gets 2 lines only with room
        _x, _w, th = p.text(PAD, "» " + s["heard"], DIM, maxw=R - PAD, lines=asked)
        p.y += th + 2
        p.text(PAD, s["answer"] or "", FG, maxw=R - PAD, lines=max(1, room - min(asked, round(th / LINE) or 1)))
    else:
        p.text(PAD, "» Say “%s, set a timer for 10 minutes”" % (s["name"] or "…"), DIM, maxw=R - PAD)
    return p.hits


class Card(Gtk.Window):
    def __init__(self, app):
        super().__init__(type=Gtk.WindowType.TOPLEVEL, title="BPSS Assistant card")
        self.app = app
        self.set_wmclass("bpss-assistant-card", "BPSS Assistant")
        self.set_decorated(False)
        self.set_type_hint(Gdk.WindowTypeHint.DESKTOP)
        self.set_keep_below(True)
        self.stick()
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_accept_focus(False)
        self.set_focus_on_map(False)
        self.set_resizable(False)
        self.set_app_paintable(True)
        vis = self.get_screen().get_rgba_visual()
        if vis is not None:
            self.set_visual(vis)
        self.set_size_request(WIDTH, HEIGHT)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.connect("draw", self._draw)
        self.connect("button-press-event", self._press)
        self.hits = []
        self.heard = ("", "")
        self._place_id = 0
        self.place()
        Gdk.Screen.get_default().connect("monitors-changed", lambda *_: self.place_soon())
        disp = Gdk.Display.get_default()
        disp.connect("monitor-added", lambda *_: self.place_soon())
        disp.connect("monitor-removed", lambda *_: self.place_soon())
        GLib.timeout_add(1000, lambda: (self.queue_draw(), True)[1])

    def place_soon(self):
        """After the screens settle (they come back one by one, and the window manager rehomes
        windows as they do), put the card back in its corner: now, then again 1.5 s after the
        last change."""
        self.place()
        if self._place_id:
            GLib.source_remove(self._place_id)
        self._place_id = GLib.timeout_add(1500, self._place_later)

    def _place_later(self):
        self._place_id = 0
        self.place()
        return False

    def place(self):
        """Top left of the main screen, mirroring the HUD (top right of the primary screen)."""
        mon = main_monitor()
        if mon is None:
            return
        geo = mon.get_geometry()
        self.move(geo.x + GAP, geo.y + GAP)

    def snapshot(self):
        a = self.app
        items = a.items
        coming = sorted(items.of("remind", "every", "schedule"), key=lambda i: i["due"] or 0)
        return {
            "now": dt.datetime.now(), "name": (a.settings.get("name") or "").strip(),
            "state": "muted" if a.settings.get("muted") else a.ears_state, "mic": a.mic_name(),
            "timers": items.of("timer"), "coming": [c for c in coming if c["due"]],
            "music": a.player.now() if getattr(a, "player", None) else None,
            "heard": self.heard[0], "answer": self.heard[1],
        }

    def show_heard(self, heard, answer):
        self.heard = (heard or "", answer or "")
        self.queue_draw()

    def _draw(self, w, cr):
        self.hits = draw(cr, self.get_allocated_width(), self.get_allocated_height(), self.snapshot())
        return True

    def _press(self, w, ev):
        if ev.button == 3:
            self.app.tray_menu().popup_at_pointer(ev)
            return True
        if ev.type == Gdk.EventType._2BUTTON_PRESS:
            self.app.present_window()
            return True
        for x0, y0, x1, y1, action in self.hits:
            if x0 <= ev.x <= x1 and y0 <= ev.y <= y1:
                self.app.card_action(action)
                return True
        return False
