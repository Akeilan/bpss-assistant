"""Echo cancelling: the microphone with this machine's own sound taken out of it.

The music it plays, its voice and its chimes come out of the speaker and back in through the mic,
where its name sung in a song, or said on a video, can wake it. PipeWire's echo-cancel module
(WebRTC's canceller) takes what the speaker is playing as a reference and subtracts it from the
mic, so what's left is the room: people talking. It only knows this machine's own sound; a TV or
another Assistant's speaker isn't played through it and stays in.

It runs as a small PipeWire client of its own (`pipewire -c <conf>`), started with the microphone
and stopped with it, and it dies with the Assistant. Its output is a source the mic reader records
from instead of the mic. Without PipeWire or the module (a Kodi box on plain ALSA) nothing starts,
and the mic is read as it is."""
import ctypes
import os
import shutil
import signal
import subprocess
import time

MODULE = "libpipewire-module-echo-cancel.so"
WEBRTC = "libspa-aec-webrtc.so"
PREFIX = "bpss-assistant-aec"       # node names start with it: left out of the microphone list

CONF = """context.properties = { log.level = 1 }
context.spa-libs = { audio.convert.* = audioconvert/libspa-audioconvert  support.* = support/libspa-support }
context.modules = [
  { name = libpipewire-module-rt flags = [ ifexists nofail ] }
  { name = libpipewire-module-protocol-native }
  { name = libpipewire-module-client-node }
  { name = libpipewire-module-adapter }
  { name = libpipewire-module-echo-cancel
    args = {
      library.name = aec/libspa-aec-webrtc
      # the reference is what the speaker plays (its monitor), all of this machine's sound, not
      # only what goes through a sink of the module's own: nothing has to be rerouted
      monitor.mode = true
      audio.channels = 1
      audio.position = [ MONO ]
      # no gain control (the loudness checks expect the mic's own level) and no noise suppression
      # (Whisper does better with the room left in); the delay to the speaker is found by itself
      aec.args = { webrtc.gain_control = false webrtc.noise_suppression = false
                   webrtc.extended_filter = true webrtc.delay_agnostic = true webrtc.high_pass_filter = true }
      capture.props = { node.name = "%(name)s.mic" node.passive = true %(mic)s }
      source.props = { node.name = "%(name)s" node.description = "BPSS Assistant (echo cancelled)"
                       priority.session = 0 priority.driver = 0 }
      sink.props = { node.name = "%(name)s.ref" node.passive = true %(speaker)s }
      playback.props = { node.name = "%(name)s.out" }
    }
  }
]
"""


LIBDIRS = ("/usr/lib/x86_64-linux-gnu", "/usr/lib/aarch64-linux-gnu", "/usr/lib/arm-linux-gnueabihf", "/usr/lib64", "/usr/lib")


def available():
    """PipeWire, its pulse server (for parec) and the module with WebRTC's canceller are all here."""
    if not (shutil.which("pipewire") and shutil.which("pactl") and shutil.which("parec")):
        return False
    mod = any(os.path.exists(os.path.join(d, "pipewire-0.3", MODULE)) for d in LIBDIRS)
    aec = any(os.path.exists(os.path.join(d, "spa-0.2", "aec", WEBRTC)) for d in LIBDIRS)
    return mod and aec


def _quote(s):
    return '"%s"' % s.replace("\\", "\\\\").replace('"', '\\"')


def _source_up(name):
    try:
        out = subprocess.run(["pactl", "list", "short", "sources"], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    return any(l.split("\t")[1:2] == [name] for l in out.splitlines())


def _die_with_parent():
    """In the child, before exec: SIGTERM when the Assistant goes, however it goes."""
    try:
        ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGTERM)     # PR_SET_PDEATHSIG
    except Exception:       # noqa: BLE001
        pass


class EchoCancel:
    """One canceller between a mic and a speaker ("" = the system's default, followed as it
    changes). start() gives the source to record from, or None if it couldn't start."""

    def __init__(self, log=lambda *a: None):
        self.log = log
        self.proc = None
        self.name = None

    def start(self, mic="", speaker="", wait=4.0):
        self.stop()
        if not available():
            self.log("echo cancelling: PipeWire's echo-cancel module isn't here; the mic as it is")
            return None
        self.name = "%s-%d" % (PREFIX, os.getpid())
        conf = CONF % {"name": self.name,
                       "mic": "target.object = %s" % _quote(mic) if mic else "",
                       "speaker": "target.object = %s" % _quote(speaker) if speaker else ""}
        run = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
        path = os.path.join(run, "%s.conf" % self.name)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(conf)
        try:
            self.proc = subprocess.Popen(["pipewire", "-c", path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, preexec_fn=_die_with_parent)
            end = time.time() + wait
            while time.time() < end:
                if self.proc.poll() is not None:
                    break
                if _source_up(self.name):
                    self.log("echo cancelling: on (%s; reference: %s)" % (mic or "the default mic", speaker or "the default speaker"))
                    return self.name
                time.sleep(0.1)
            self.log("echo cancelling: didn't start (%s); the mic as it is" %
                     ("exit %s" % self.proc.returncode if self.proc.poll() is not None else "no source after %.0fs" % wait))
            self.stop()
            return None
        finally:
            try:
                os.unlink(path)     # read once at start
            except OSError:
                pass

    def stop(self):
        p, self.proc = self.proc, None
        if p is not None:
            try:
                p.terminate()
                p.wait(timeout=2)
            except Exception:       # noqa: BLE001
                try:
                    p.kill()
                except Exception:   # noqa: BLE001
                    pass
