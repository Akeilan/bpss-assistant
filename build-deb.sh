#!/bin/sh
# Builds BPSS Assistant's packages into OUTDIR (default: here).
#   ./build-deb.sh OUTDIR        bpss-assistant_<version>_all.deb: the program, icon and menu entry
#   ./build-deb.sh OUTDIR data   also the four that carry what it runs on, from third_party/:
#     bpss-assistant-runtime_<v>_amd64.deb   the Python libraries (Vosk, faster-whisper, CTranslate2,
#                                            ONNX Runtime, NumPy...), for Python 3.12 (Ubuntu 24.04)
#     bpss-assistant-speech_<v>_all.deb      Vosk's small English model and the Piper voice
#     bpss-assistant-whisper-1/-2_<v>_all.deb  Whisper base.en, its weights split in two halves
#   The data packages seldom change: build them once, then reuse the same files in later releases.
# No file of a package source may pass 100 MB (GitHub Pages), so each package is checked.
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
VERSION="$(sed -n 's/^Version: //p' "$HERE/packaging/DEBIAN/control")"
APPV="$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$HERE/app/bpss_assistant/__init__.py")"
[ "$VERSION" = "$APPV" ] || { echo "version mismatch: control $VERSION, app $APPV"; exit 1; }
DATAV=1.0.0
OUT="${1:-$HERE}"
TP="$HERE/third_party"
SITE="$TP/venv/lib/python3.12/site-packages"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

deb() {   # deb STAGEDIR FILE
  SIZE="$(du -sk --exclude=DEBIAN "$1" | cut -f1)"
  sed -i "s/^Installed-Size: .*/Installed-Size: $SIZE/" "$1/DEBIAN/control"
  dpkg-deb --root-owner-group --build -Zxz -z6 "$1" "$OUT/$2" >/dev/null
  B="$(stat -c%s "$OUT/$2")"
  [ "$B" -lt 99000000 ] || { echo "$2 is $B bytes: over the 100 MB limit"; exit 1; }
  echo "Built $OUT/$2 ($((B / 1000000)) MB)"
}

control() {   # control DIR PACKAGE ARCH DEPENDS DESCRIPTION...
  D="$1"; P="$2"; A="$3"; DEP="$4"; shift 4
  mkdir -p "$D/DEBIAN"
  {
    echo "Package: $P"; echo "Version: $DATAV"; echo "Section: utils"; echo "Priority: optional"
    echo "Architecture: $A"; echo "Installed-Size: 1"
    [ -n "$DEP" ] && echo "Depends: $DEP"
    echo "Maintainer: BPSS contributors"; echo "Description: $1"; shift
    for l in "$@"; do echo " $l"; done
  } > "$D/DEBIAN/control"
}

# ---- the program
A="$STAGE/app"
cp -a "$HERE/packaging/root" "$A"
mkdir -p "$A/usr/lib/bpss-assistant"
cp -a "$HERE/app/bpss_assistant" "$A/usr/lib/bpss-assistant/"
find "$A/usr/lib/bpss-assistant" -name '__pycache__' -prune -exec rm -rf {} +
install -Dm644 "$HERE/NOTICE" "$A/usr/share/doc/bpss-assistant/NOTICE"
install -Dm644 "$HERE/LICENSE" "$A/usr/share/doc/bpss-assistant/LICENSE"
mkdir -p "$A/DEBIAN"
cp "$HERE/packaging/DEBIAN/"* "$A/DEBIAN/"
chmod 755 "$A/DEBIAN/postinst" "$A/DEBIAN/prerm" "$A/DEBIAN/postrm" "$A/usr/bin/bpss-assistant"
deb "$A" "bpss-assistant_${VERSION}_all.deb"

build_kokoro() {
  L=usr/lib/bpss-assistant
  DOC=usr/share/doc
  K="$TP/models/kokoro"
  K1="$STAGE/k1"; K2="$STAGE/k2"
  mkdir -p "$K1/$L/models/kokoro" "$K2/$L/models/kokoro"
  cp "$K/kokoro-v1.0.int8.onnx" "$K1/$L/models/kokoro/"
  cp "$K/voices-v1.0.bin" "$K/gb_gold.json" "$K/gb_silver.json" "$K/us_gold.json" "$K/us_silver.json" "$K2/$L/models/kokoro/"
  install -Dm644 "$HERE/NOTICE" "$K1/$DOC/bpss-assistant-kokoro-1/NOTICE"
  install -Dm644 "$HERE/NOTICE" "$K2/$DOC/bpss-assistant-kokoro-2/NOTICE"
  control "$K1" bpss-assistant-kokoro-1 all "bpss-assistant-kokoro-2 (= $DATAV)" \
    "Kokoro-82M INT8 voice model for BPSS Assistant (part 1 of 2)" \
    "hexgrad's Kokoro-82M v1.0 INT8 ONNX model (Apache-2.0), used by" \
    "BPSS Assistant's pure-Python Kokoro backend with Misaki English lexicons."
  control "$K2" bpss-assistant-kokoro-2 all "" \
    "Kokoro-82M voice styles and Misaki English lexicons (part 2 of 2)" \
    "Multi-voice style vectors (voices-v1.0.bin, Apache-2.0) and Misaki" \
    "gold/silver British and American English lexicons (Apache-2.0)."
  deb "$K1" "bpss-assistant-kokoro-1_${DATAV}_all.deb"
  deb "$K2" "bpss-assistant-kokoro-2_${DATAV}_all.deb"
}

if [ "$2" = "kokoro" ]; then build_kokoro; exit 0; fi
[ "$2" = "data" ] || exit 0
build_kokoro
L=usr/lib/bpss-assistant
DOC=usr/share/doc

# ---- the libraries (PyAV and the packaging tools left out)
R="$STAGE/runtime"
mkdir -p "$R/$L/vendor"
tar -C "$SITE" --exclude='__pycache__' --exclude='./pip' --exclude='./pip-*' --exclude='./setuptools*' \
    --exclude='./wheel' --exclude='./wheel-*' --exclude='./_distutils_hack' --exclude='./distutils-precedence.pth' \
    --exclude='./av' --exclude='./av.libs' --exclude='./av-*' --exclude='./bin' -cf - . | tar -C "$R/$L/vendor" -xf -
cp -a "$HERE/packaging/stubs/av" "$R/$L/vendor/"
install -Dm644 "$HERE/NOTICE" "$R/$DOC/bpss-assistant-runtime/NOTICE"
control "$R" bpss-assistant-runtime amd64 "python3 (>= 3.12), python3 (<< 3.13), libc6 (>= 2.28), libgomp1" \
  "Python libraries for BPSS Assistant" \
  "Vosk, faster-whisper, CTranslate2, ONNX Runtime, NumPy and what they need," \
  "for BPSS Assistant's own use, in /usr/lib/bpss-assistant/vendor. Licences" \
  "are listed in /usr/share/doc/bpss-assistant-runtime/NOTICE."
deb "$R" "bpss-assistant-runtime_${DATAV}_amd64.deb"

# ---- the wake-word model and the voice
S="$STAGE/speech"
mkdir -p "$S/$L/models/piper"
cp -a "$TP/models/vosk-model-small-en-us-0.15" "$S/$L/models/"
cp -a "$TP/models/piper/en_US-ljspeech-medium.onnx" "$TP/models/piper/en_US-ljspeech-medium.onnx.json" \
      "$TP/models/piper/en_US-ljspeech-medium.MODEL_CARD" "$S/$L/models/piper/"
install -Dm644 "$HERE/NOTICE" "$S/$DOC/bpss-assistant-speech/NOTICE"
control "$S" bpss-assistant-speech all "" \
  "listening model and voice for BPSS Assistant" \
  "Vosk's small US English model (Apache-2.0), which listens for the assistant's" \
  "name, and the Piper LJSpeech medium voice (trained on the public-domain" \
  "LJ Speech recordings)."
deb "$S" "bpss-assistant-speech_${DATAV}_all.deb"

# ---- the extra voices, one package each (each well under 100 MB)
voice_pkg() {   # voice_pkg PACKAGE MODEL "DESCRIPTION" "LINE..."
  P="$1"; MOD="$2"; shift 2
  V="$STAGE/$P"
  mkdir -p "$V/$L/models/piper"
  cp "$TP/models/piper/$MOD.onnx" "$TP/models/piper/$MOD.onnx.json" "$TP/models/piper/$MOD.MODEL_CARD" "$V/$L/models/piper/"
  install -Dm644 "$HERE/NOTICE" "$V/$DOC/$P/NOTICE"
  control "$V" "$P" all "" "$@"
  deb "$V" "${P}_${DATAV}_all.deb"
}
voice_pkg bpss-assistant-voice-norman en_US-norman-medium \
  "Norman, an American English male voice for BPSS Assistant" \
  "Piper voice en_US-norman-medium (MIT), trained by Bryce Beattie on" \
  "public-domain LibriVox recordings."
voice_pkg bpss-assistant-voice-aru en_GB-aru-medium \
  "Arthur and Albert, British English male voices for BPSS Assistant" \
  "Piper voice en_GB-aru-medium (12 readers from the University of Liverpool's" \
  "ARU speech corpus, CC BY 4.0), of which BPSS Assistant offers reader 12 as" \
  "Arthur and reader 01 as Albert."

voice_pkg bpss-assistant-voice-northern-english-male en_GB-northern_english_male-medium \
  "Northern, a British English male voice for BPSS Assistant" \
  "Piper voice en_GB-northern_english_male-medium, made from Google's crowdsourced" \
  "UK and Ireland English dialect recordings (OpenSLR 83, CC BY-SA 4.0); the voice" \
  "is shared under the same licence."

# ---- Whisper, in two halves
W1="$STAGE/w1"; W2="$STAGE/w2"
mkdir -p "$W1/$L/models/whisper-base.en" "$W2/$L/models/whisper-base.en"
M="$TP/models/whisper-base.en"
cp "$M/config.json" "$M/tokenizer.json" "$M/vocabulary.txt" "$W1/$L/models/whisper-base.en/"
HALF=$(( $(stat -c%s "$M/model.bin") / 2 ))
head -c "$HALF" "$M/model.bin" > "$W1/$L/models/whisper-base.en/model.bin.1"
tail -c +$((HALF + 1)) "$M/model.bin" > "$W2/$L/models/whisper-base.en/model.bin.2"
cat "$W1/$L/models/whisper-base.en/model.bin.1" "$W2/$L/models/whisper-base.en/model.bin.2" | cmp -s - "$M/model.bin" \
  || { echo "the Whisper halves don't rejoin"; exit 1; }
install -Dm644 "$HERE/NOTICE" "$W1/$DOC/bpss-assistant-whisper-1/NOTICE"
install -Dm644 "$HERE/NOTICE" "$W2/$DOC/bpss-assistant-whisper-2/NOTICE"
control "$W1" bpss-assistant-whisper-1 all "bpss-assistant-whisper-2 (= $DATAV)" \
  "Whisper speech recognition model for BPSS Assistant (part 1 of 2)" \
  "OpenAI's Whisper base.en (MIT) in CTranslate2's format, which BPSS Assistant" \
  "uses to understand requests. The weights come in two packages."
control "$W2" bpss-assistant-whisper-2 all "" \
  "Whisper speech recognition model for BPSS Assistant (part 2 of 2)" \
  "The second half of Whisper base.en's weights for BPSS Assistant."
deb "$W1" "bpss-assistant-whisper-1_${DATAV}_all.deb"
deb "$W2" "bpss-assistant-whisper-2_${DATAV}_all.deb"
