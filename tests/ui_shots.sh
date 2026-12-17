#!/bin/sh
# Screenshots on the hidden test display :7 in light, dark and first-run. Usage: tests/ui_shots.sh OUTDIR
cd "$(dirname "$0")/.." || exit 1
mkdir -p "$1"
for m in light dark first; do
  DISPLAY=:7 NO_AT_BRIDGE=1 GTK_A11Y=none dbus-run-session -- timeout 60 python3 tests/ui_shots.py "$1" $m 2>&1 | grep -v "^LOG\|Gtk-WARNING.*shot" | tail -5
done
