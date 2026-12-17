"""The Assistant's look, Solarpunk Dream: its colour is teal. The light version runs the title bar
from teal into gold over a sun-washed band (gold, cream, a wash of teal) with a gold line; the dark
version is moonlit, as Music Player's is (magenta there, teal here): the title bar runs into
moonlight blue over a deep indigo band with a silver line. Every colour is set here, so the desktop
theme never shows through."""

LIGHT = dict(
    accent="#0f8a8a", accent_dark="#0b6b6b", accent_fg="#ffffff", accent_soft="#d8efec", accent_text="#0b5c5a",
    title="#0f8a8a", title2="#c9a24a", title_fg="#ffffff",
    band="linear-gradient(to right, #f6e3a8 0%, #eef0cf 55%, #d6efe9 100%)", band_line="#c98f22",
    bg="#fffdf6", fg="#2e261a", dim="#6b5f3e", head="#9a7a2a", line="#e6d9b3",
    card="#ffffff", card_line="#e6d9b3", entry="#ffffff", btn="#ffffff", btn_line="#c9b78a", btn_fg="#2e261a",
    big="#2a2c3a", bubble="#fffdf6", alert_line="#c98f22", winbtn="alpha(#0f8a8a, 0.45)", winbtn_hover="alpha(#0f8a8a, 0.75)",
)
DARK = dict(
    accent="#2fb3ad", accent_dark="#1d8a85", accent_fg="#0d1418", accent_soft="#1f3b45", accent_text="#9fe3dc",
    title="#13706f", title2="#5b6a9a", title_fg="#ffffff",
    band="linear-gradient(to right, #2b3150 0%, #2a2d3c 55%, #1f3a40 100%)", band_line="#9fb0d6",
    bg="#1c1d26", fg="#e6e8f2", dim="#a7adc4", head="#9fb0d6", line="#3c4058",
    card="#232539", card_line="#3c4058", entry="#171821", btn="#2c2f3e", btn_line="#4a4f6a", btn_fg="#e6e8f2",
    big="#d6e2ff", bubble="#232539", alert_line="#9fb0d6", winbtn="alpha(#13706f, 0.6)", winbtn_hover="alpha(#2fb3ad, 0.7)",
)

FONT = '"Noto Sans", "Open Sans", "Ubuntu", sans-serif'

CSS = """
.asst, .asst.background, .asst-dialog, .asst-dialog.background { background-color: %(bg)s; color: %(fg)s;
  font-family: %(font)s; }
.asst label, .asst-dialog label { color: %(fg)s; }
.asst .dim, .asst-dialog .dim { color: %(dim)s; }
.asst .head { color: %(head)s; font-size: 9pt; font-weight: bold; }
.asst .heard { color: %(dim)s; font-style: italic; }
.asst .answer { color: %(accent_text)s; }
.asst-band { background-image: %(band)s; border-bottom: 2px solid %(band_line)s; padding: 10px 14px; }
.asst-band label.state { font-size: 13pt; font-weight: bold; }
.asst-mic { border-radius: 99px; min-width: 44px; min-height: 44px; background-image: none; background-color: %(accent)s;
  border: none; box-shadow: none; }
.asst-mic image { color: %(accent_fg)s; }
.asst-mic.off { background-color: %(btn_line)s; }
.asst-mic.live { background-color: %(alert_line)s; }
.asst button.plain, .asst-dialog button.plain, .asst-dialog button:not(.suggested-action):not(.titlebutton) {
  background-image: none; background-color: %(btn)s; color: %(btn_fg)s; border: 1px solid %(btn_line)s;
  border-radius: 6px; box-shadow: none; text-shadow: none; padding: 3px 12px; }
.asst button.plain label, .asst button.plain image, .asst-dialog button label { color: %(btn_fg)s; }
.asst button.go, .asst-dialog button.suggested-action { background-image: none; background-color: %(accent)s;
  border: 1px solid %(accent_dark)s; border-radius: 6px; padding: 3px 14px; box-shadow: none; }
.asst button.go label, .asst button.go image, .asst-dialog button.suggested-action label { color: %(accent_fg)s; }
.asst button.x { background: transparent; border: none; box-shadow: none; padding: 2px; min-width: 20px; min-height: 20px; }
.asst button.x image { color: %(dim)s; }
.asst button.x:hover { background-color: alpha(%(fg)s, 0.08); }
.asst .card { background-color: %(card)s; border: 1px solid %(card_line)s; border-radius: 8px; padding: 8px 10px; }
.asst .card image.kind { color: %(accent)s; }
.asst .card label.big { font-family: "DejaVu Sans Mono", monospace; font-size: 14pt; color: %(accent_text)s; }
.asst .card label.what { font-weight: bold; }
.asst .pill { background-color: %(accent_soft)s; color: %(accent_text)s; border-radius: 99px; padding: 0 8px; font-size: 8pt; }
.asst .empty { color: %(dim)s; padding: 6px 2px; }
.asst scrolledwindow, .asst viewport { background-color: transparent; border: none; }
.asst entry, .asst-dialog entry, .asst-dialog spinbutton { background-color: %(entry)s; color: %(fg)s; border: 1px solid %(btn_line)s;
  border-radius: 5px; box-shadow: none; }
.asst-dialog combobox button { background-image: none; background-color: %(entry)s; color: %(fg)s; border: 1px solid %(btn_line)s; }
.asst-dialog combobox button cellview { color: %(fg)s; }
.asst-dialog scale trough { background-color: %(line)s; border: none; min-height: 4px; }
.asst-dialog scale highlight { background-image: none; background-color: %(accent)s; border-color: %(accent)s; }
.asst-dialog checkbutton check, .asst-dialog radiobutton radio { background-image: none; background-color: %(entry)s;
  border: 1px solid %(btn_line)s; color: transparent; }
.asst-dialog checkbutton check:checked, .asst-dialog radiobutton radio:checked { background-color: %(accent)s;
  border-color: %(accent_dark)s; color: %(accent_fg)s; }
.asst entry selection, .asst-dialog entry selection, .asst-dialog spinbutton selection, .asst label selection {
  background-color: %(accent)s; color: %(accent_fg)s; }
.asst-dialog progressbar progress { background-image: none; background-color: %(accent)s; border-color: %(accent)s; }
.asst-dialog progressbar trough { background-color: %(line)s; }
.asst-dialog scale slider { background-image: none; background-color: %(btn)s; border: 1px solid %(btn_line)s; min-width: 14px; min-height: 14px; }
.asst-dialog checkbutton check, .asst-dialog switch { border-color: %(btn_line)s; }
.asst-dialog switch:checked { background-color: %(accent)s; }
.asst-dialog .level trough { background-color: %(line)s; min-height: 6px; }
.asst-dialog .level progress, .asst-dialog levelbar block.filled { background-color: %(accent)s; }
.asst-dialog levelbar block { background-color: %(line)s; border: none; min-height: 6px; }
.asst-dialog .note { color: %(dim)s; font-size: 9pt; }

/* the title bar, in the suite's way: the app's colour warming toward gold (moonlight when dark) */
.asst > headerbar, .asst-dialog > headerbar, .asst headerbar.titlebar, .asst-dialog headerbar.titlebar {
  background-image: linear-gradient(to right, %(title)s 0%%, %(title)s 45%%, %(title2)s 100%%);
  background-color: %(title)s; color: %(title_fg)s; border: none; box-shadow: none; min-height: 30px; padding: 0 4px; }
.asst > headerbar label, .asst-dialog > headerbar label { color: %(title_fg)s; }
.asst > headerbar button.titlebutton, .asst-dialog > headerbar button.titlebutton {
  background-image: none; background-color: %(winbtn)s; border: none; box-shadow: none; color: %(title_fg)s;
  border-radius: 6px; margin: 4px 1px; -gtk-icon-shadow: 0 1px 2px alpha(#000000, 0.35); }
.asst-dialog > headerbar button.titlebutton:hover, .asst > headerbar button.titlebutton:hover { background-color: %(winbtn_hover)s; }
.asst > headerbar button.titlebutton.close:hover { background-color: #e81123; }
.asst > headerbar:backdrop { background-image: none; background-color: %(title)s; }

/* the bubble that shows when it wakes, and the alert */
.asst-bubble, .asst-bubble.background { background-color: transparent; }
.asst-bubble .shell { background-color: %(bubble)s; border: 2px solid %(accent)s; border-radius: 14px; padding: 10px 14px; }
.asst-bubble .shell.alert { border-color: %(alert_line)s; }
.asst-bubble label { color: %(fg)s; }
.asst-bubble .dim { color: %(dim)s; }
.asst-bubble label.big { font-weight: bold; font-size: 11pt; }
.asst-bubble button { background-image: none; background-color: %(accent)s; border: none; border-radius: 6px; padding: 2px 12px; box-shadow: none; }
.asst-bubble button label { color: %(accent_fg)s; }
.asst-bubble button.plain { background-color: transparent; border: 1px solid %(btn_line)s; }
.asst-bubble button.plain label { color: %(fg)s; }
"""


def css(dark):
    p = dict(DARK if dark else LIGHT)
    p["font"] = FONT
    return CSS % p


def colours(dark):
    return DARK if dark else LIGHT
