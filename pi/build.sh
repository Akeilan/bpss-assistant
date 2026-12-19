#!/bin/sh
# Builds and starts BPSS Assistant on a Kodi box: copies the code, the models and this recipe to the
# box, builds the image there (it pulls Ubuntu 24.04 arm64 and the arm64 libraries), and (re)starts
# the container with run.sh.
#   pi/build.sh root@BOX [MODELS]     MODELS: the installed models (default /usr/lib/bpss-assistant/models)
# ssh options (a host key alias...) go in SSH_OPTS.
set -e
BOX="${1:?usage: pi/build.sh root@BOX [MODELS]}"
MODELS="${2:-/usr/lib/bpss-assistant/models}"
HERE="$(cd "$(dirname "$0")" && pwd)"
CTX="$(mktemp -d)"
trap 'rm -rf "$CTX"' EXIT
cp "$HERE/Dockerfile" "$HERE/asound.conf" "$HERE/run.sh" "$HERE/kodi-asound.conf" "$HERE/kodi-shared-audio.sh" "$CTX/"
mkdir -p "$CTX/stubs"
cp -a "$HERE/../packaging/stubs/av" "$CTX/stubs/"
tar -C "$HERE/../app" --exclude=__pycache__ -cf - bpss_assistant | tar -C "$CTX" -xf -
# the models change seldom: they're sent only when the box lacks them or they differ
ssh $SSH_OPTS "$BOX" 'mkdir -p /storage/.bpss-assistant-build/models'
tar -C "$CTX" -cf - . | ssh $SSH_OPTS "$BOX" 'cd /storage/.bpss-assistant-build && rm -rf bpss_assistant stubs && tar -xf -'
for m in "$MODELS"/*; do
  n="$(basename "$m")"
  here="$(cd "$m" && find . -type f -exec md5sum {} + | sort | md5sum | cut -c1-32)"
  there="$(ssh $SSH_OPTS "$BOX" "cd /storage/.bpss-assistant-build/models/$n 2>/dev/null && find . -type f -exec md5sum {} + | sort | md5sum | cut -c1-32" || true)"
  if [ "$here" != "$there" ]; then
    echo "sending model $n"
    tar -C "$MODELS" -cf - "$n" | ssh $SSH_OPTS "$BOX" "cd /storage/.bpss-assistant-build/models && rm -rf '$n' && tar -xf -"
  fi
done
ssh $SSH_OPTS "$BOX" 'cd /storage/.bpss-assistant-build && docker build -t bpss-assistant . && sh run.sh'
