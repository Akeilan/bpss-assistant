#!/bin/sh
# (Re)starts BPSS Assistant on the Kodi box, from the image build.sh made. Its settings, password,
# timers and reminders stay in /storage/bpss-assistant (kept across rebuilds). It starts again by
# itself with the box (Docker's restart policy), and listens on the home network on port 8765.
set -e
mkdir -p /storage/bpss-assistant
chown 1000 /storage/bpss-assistant
AUDIO_GID="$(ls -ln /dev/snd/controlC0 | awk '{print $4}')"   # BusyBox stat has no -c
TZ_NAME="$(sed -n 's/^TIMEZONE=//p' /storage/.cache/timezone 2>/dev/null)"
docker rm -f bpss-assistant >/dev/null 2>&1 || true
docker run -d --name bpss-assistant --restart unless-stopped \
  --network host --ipc host --device /dev/snd --group-add "$AUDIO_GID" \
  -e TZ="${TZ_NAME:-UTC}" -e BPSS_ASSISTANT_DEBUG=1 \
  -v /storage/bpss-assistant:/data \
  bpss-assistant
echo "BPSS Assistant started: http://$(hostname):8765/"
