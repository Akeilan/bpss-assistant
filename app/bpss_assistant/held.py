"""Audio kept for a message to another Assistant (relay.py), on the machine that recorded it and on
the one that plays it. It is held in one buffer that can be wiped: once the machine is done with
it (sent, or played), a 15-second timer starts, and when it runs out the buffer is overwritten with
zeros and emptied. Nothing of it is ever written to disk.

Copies are kept to a minimum: the buffer itself is what's sent, and what's played is a scaled copy
wiped as soon as the player has it."""
import threading
import time

KEEP_AFTER_USE = 15.0           # seconds: the user's rule, on both machines


def _log(*a):
    from .hearing import log
    log("audio:", *a)


class Held:
    def __init__(self, data, what="message audio"):
        self.buf = data if isinstance(data, bytearray) else bytearray(data)
        self.what = what
        self.lock = threading.Lock()
        self.timer = None
        self.born = time.monotonic()
        self.wiped = False

    def __len__(self):
        return len(self.buf)

    def view(self):
        """The audio without a copy (empty once wiped)."""
        return memoryview(self.buf)

    def done(self, after=KEEP_AFTER_USE):
        """Finished with it: wiped `after` seconds from now (a second call restarts nothing)."""
        with self.lock:
            if self.wiped or self.timer is not None:
                return
            self.timer = threading.Timer(after, self.wipe)
            self.timer.daemon = True
            self.timer.start()
        _log("%s (%d bytes) will be wiped in %.0f s" % (self.what, len(self.buf), after))

    def wipe(self):
        with self.lock:
            if self.wiped:
                return
            n = len(self.buf)
            self.buf[:] = bytes(n)      # overwritten with zeros, then emptied
            try:
                del self.buf[:]
            except BufferError:         # something still looks at it: zeros it is, and it's let go
                self.buf = bytearray()
            self.wiped = True
            if self.timer is not None and self.timer is not threading.current_thread():
                self.timer.cancel()
        _log("%s wiped (%d bytes, %.1f s after it was made)" % (self.what, n, time.monotonic() - self.born))


def wipe_bytes(b):
    """Zero a bytearray in place (a scaled or cut copy, once used)."""
    if isinstance(b, bytearray):
        b[:] = bytes(len(b))
        try:
            del b[:]
        except BufferError:
            pass


MAX_WAITING = 4                 # messages taken but not played yet, on one Assistant


class Waiting:
    """How many messages are waiting to be played (each holds its audio until then): at most
    MAX_WAITING; one more is refused, so the sender hears that the speaker is busy."""
    def __init__(self, most=MAX_WAITING):
        self.most = most
        self.n = 0
        self.lock = threading.Lock()

    def enter(self):
        with self.lock:
            if self.n >= self.most:
                return False
            self.n += 1
            return True

    def leave(self):
        with self.lock:
            self.n = max(0, self.n - 1)
