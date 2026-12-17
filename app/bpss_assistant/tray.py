"""The tray icon. An XApp status icon where the desktop shows those (Orrery's panel, Cinnamon, MATE,
Xfce); otherwise an AppIndicator (GNOME with the extension, KDE). Either click opens its menu."""
import os

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

from . import APP_NAME  # noqa: E402

_SRC_ICONS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                          "packaging", "root", "usr", "share", "icons", "hicolor", "scalable", "apps")


def icon(name):
    """The icon's name when it's installed, else its file (running from the source)."""
    if Gtk.IconTheme.get_default().has_icon(name):
        return name
    path = os.path.join(_SRC_ICONS, name + ".svg")
    return path if os.path.exists(path) else name


class Tray:
    def __init__(self, menu_fn, on_activate):
        self.kind = None
        self.icon = None
        self.menu_fn = menu_fn
        try:
            gi.require_version("XApp", "1.0")
            from gi.repository import XApp
            self.icon = XApp.StatusIcon()
            self.icon.set_name("bpss-assistant")
            self.icon.set_icon_name(icon("bpss-assistant"))
            self.icon.set_tooltip_text(APP_NAME)
            self.icon.set_primary_menu(menu_fn())
            self.icon.set_secondary_menu(menu_fn())
            self.icon.set_visible(True)
            self.kind = "xapp"
            return
        except (ValueError, ImportError):
            pass
        try:
            gi.require_version("AyatanaAppIndicator3", "0.1")
            from gi.repository import AyatanaAppIndicator3 as AI
            self.icon = AI.Indicator.new("bpss-assistant", icon("bpss-assistant"), AI.IndicatorCategory.APPLICATION_STATUS)
            self.icon.set_status(AI.IndicatorStatus.ACTIVE)
            self.icon.set_title(APP_NAME)
            self.icon.set_menu(menu_fn())
            self.kind = "indicator"
        except (ValueError, ImportError):
            self.kind = None

    def refresh(self, tooltip=None, muted=False, card=True):
        """The tooltip, and a new menu only when its ticks change (never under an open menu)."""
        key = (bool(muted), bool(card))
        rebuild = key != getattr(self, "_key", None)
        self._key = key
        name = icon("bpss-assistant-muted" if muted else "bpss-assistant")
        if self.kind == "xapp":
            if rebuild:
                self.icon.set_primary_menu(self.menu_fn())
                self.icon.set_secondary_menu(self.menu_fn())
                self.icon.set_icon_name(name)
            if tooltip:
                self.icon.set_tooltip_text(tooltip)
        elif self.kind == "indicator" and rebuild:
            self.icon.set_menu(self.menu_fn())
            self.icon.set_icon_full(name, tooltip or APP_NAME)
