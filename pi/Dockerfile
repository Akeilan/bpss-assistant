# BPSS Assistant without a screen, for a Kodi box (LibreELEC on a Raspberry Pi, with its Docker
# add-on): Ubuntu 24.04 arm64, the Assistant's own code, its models, and the Python libraries it
# runs on, the same versions as the desktop's bpss-assistant-runtime. Built by pi/build.sh.
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-pip alsa-utils espeak-ng ca-certificates libgomp1 libatomic1 tzdata \
 && rm -rf /var/lib/apt/lists/*

# the libraries, in the same place as on the desktop (/usr/lib/bpss-assistant/vendor); PyAV is
# replaced by the same stub (faster-whisper imports it, the Assistant never decodes files)
RUN python3 -m pip install --no-cache-dir --break-system-packages --target /usr/lib/bpss-assistant/vendor \
      vosk==0.3.45 faster-whisper==1.2.1 ctranslate2==4.9.3 onnxruntime==1.32.0 numpy==2.5.5 \
 && rm -rf /usr/lib/bpss-assistant/vendor/av /usr/lib/bpss-assistant/vendor/av.libs /usr/lib/bpss-assistant/vendor/av-* \
           /usr/lib/bpss-assistant/vendor/bin \
 && python3 -m pip install --no-cache-dir --break-system-packages --prefix /usr/local yt-dlp
COPY stubs/av /usr/lib/bpss-assistant/vendor/av

COPY asound.conf /etc/asound.conf
COPY models /usr/lib/bpss-assistant/models
COPY bpss_assistant /usr/lib/bpss-assistant/bpss_assistant

# its own user; the box's audio group is added when it starts (pi/run.sh)
RUN userdel -r ubuntu 2>/dev/null; useradd --uid 1000 --create-home assistant && mkdir -p /data && chown assistant /data
USER assistant
ENV PYTHONPATH=/usr/lib/bpss-assistant BPSS_ASSISTANT_CONFIG=/data/config BPSS_ASSISTANT_DATA=/data/data \
    XDG_RUNTIME_DIR=/tmp
EXPOSE 8765
CMD ["python3", "-P", "-m", "bpss_assistant", "--headless"]
