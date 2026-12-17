"""Stand-in for PyAV (FFmpeg), which BPSS Assistant leaves out: faster-whisper imports it to decode
audio files, and the assistant only ever hands it raw samples from the microphone."""


class _NotIncluded:
    def __getattr__(self, name):
        raise RuntimeError("BPSS Assistant doesn't include PyAV: pass audio as samples, not files")


audio = error = _NotIncluded()


def open(*a, **k):  # noqa: A001
    raise RuntimeError("BPSS Assistant doesn't include PyAV: pass audio as samples, not files")
