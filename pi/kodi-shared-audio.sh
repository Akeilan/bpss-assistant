#!/bin/sh
# Run on the Kodi box (as root), once: makes the USB speaker a shared device, so BPSS Assistant can
# speak while Kodi holds it. Installs kodi-asound.conf as /storage/.config/asound.conf and points
# Kodi's audio output at it (ALSA:shared). Kodi is stopped while its settings file is changed, so
# whatever is playing stops. The old settings file is kept as guisettings.xml.before-shared-audio.
# Undo: put that file back (with Kodi stopped) and remove /storage/.config/asound.conf.
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
GUI=/storage/.kodi/userdata/guisettings.xml
cp "$HERE/kodi-asound.conf" /storage/.config/asound.conf
systemctl stop kodi
[ -e "$GUI.before-shared-audio" ] || cp "$GUI" "$GUI.before-shared-audio"
sed -i 's|<setting id="audiooutput.audiodevice"[^>]*>[^<]*</setting>|<setting id="audiooutput.audiodevice">ALSA:shared</setting>|' "$GUI"
grep -q '<setting id="audiooutput.audiodevice">ALSA:shared</setting>' "$GUI"
systemctl start kodi
echo "Kodi's audio now goes to the shared speaker (ALSA:shared)."
