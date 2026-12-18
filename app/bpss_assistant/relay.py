"""Messages between Assistants on the home network: "Jeeves, tell La Casa dinner is ready."

Finding one: every Assistant with a settings page (headless.py, on a Kodi box) answers
GET /api/hello on port 8765 with its name. The sender asks the address where it last found that
name first, then every address of its home network(s) at once (at most a /24 around each of its own
addresses); plain outgoing connections, so a firewall on the sender doesn't get in the way.

The ones found are remembered (assistants.json in the data folder), so a name it has met before but
can't find now is "offline", and a name it never met is one it "cannot find". An Assistant that
receives a message remembers its sender the same way.

The message is the speaker's own voice: the part of the request after the name, cut out of the
recording with Whisper's word times, sent as WAV in the request body (POST /api/message), with the
words as text beside it. It lives in memory only, on both sides, and is never written down: each
machine wipes it 15 seconds after it's done with it (sent, or played; held.py). A typed
request (no recording) is sent as text, and read out by the other Assistant's voice."""
import concurrent.futures
import io
import ipaddress
import json
import os
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import wave

from . import data_dir
from .held import Held, wipe_bytes
from .hearing import _key, log

PORT = 8765
PROBE_TIMEOUT = 0.8
LOCK = threading.Lock()


# ---- who's known
def _path():
    return os.path.join(data_dir(), "assistants.json")


def known():
    """{lower name: {name, host, port, seen}} of every Assistant found before."""
    try:
        with open(_path(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def remember(name, host, port):
    with LOCK:
        k = known()
        k[name.lower()] = {"name": name, "host": host, "port": port, "seen": time.time()}
        tmp = _path() + ".new"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(k, f, indent=1, sort_keys=True)
        os.replace(tmp, _path())


# ---- finding them
def hello(host, port=PORT, timeout=PROBE_TIMEOUT):
    """The Assistant's name at host, or None."""
    try:
        with urllib.request.urlopen("http://%s:%d/api/hello" % (_host(host), port), timeout=timeout) as r:
            d = json.loads(r.read(4096).decode("utf-8"))
    except (OSError, ValueError):
        return None
    name = d.get("name") if isinstance(d, dict) and d.get("assistant") == "BPSS Assistant" else None
    return name.strip() if isinstance(name, str) and name.strip() else None


def _host(h):
    return "[%s]" % h if ":" in h else h


def own_networks():
    """The home networks this machine is on, each at most a /24 around its own address."""
    nets = []
    try:
        out = subprocess.run(["ip", "-j", "-4", "addr"], capture_output=True, text=True, timeout=5).stdout
        for a in json.loads(out):
            if a.get("ifname", "").startswith(("lo", "docker", "br-", "veth", "virbr", "wg", "tun", "tap")):
                continue
            for i in a.get("addr_info") or []:
                ip = ipaddress.ip_address(i["local"])
                if not ip.is_private or ip.is_loopback:
                    continue
                net = ipaddress.ip_network("%s/%d" % (ip, max(24, int(i.get("prefixlen", 24)))), strict=False)
                nets.append((ip, net))
    except (OSError, ValueError, KeyError):
        pass
    return nets


def scan(want=None):
    """{lower name: (name, host, port)} of the Assistants answering on the home network. With want
    (a lower name), it stops as soon as that one answers."""
    found, mine = {}, set()
    hosts = []
    for ip, net in own_networks():
        mine.add(str(ip))
        hosts += [str(h) for h in net.hosts() if h != ip]
    stop = threading.Event()

    def ask(h):
        if stop.is_set():
            return
        n = hello(h)
        if n:
            found[n.lower()] = (n, h, PORT)
            if want and n.lower() == want:
                stop.set()
    with concurrent.futures.ThreadPoolExecutor(max_workers=64) as ex:
        list(ex.map(ask, hosts))
    return found


def find(name):
    """(name, host, port) of the named Assistant on the home network now, or None. Where it was
    last seen is asked first."""
    want = name.lower()
    k = known().get(want)
    if k:
        n = hello(k["host"], k.get("port", PORT))
        if n and n.lower() == want:
            remember(n, k["host"], k.get("port", PORT))
            return n, k["host"], k.get("port", PORT)
    hit = scan(want).get(want)
    if hit:
        remember(*hit)
    return hit


def match_name(words, names):
    """How many of words (from the start) are one of names, and which name: (n, name) or (0, None).
    'la casa' matches 'La Casa', 'Lacasa' and 'La Kasa' alike."""
    best = (0, None, 0.0)
    import difflib
    for name in names:
        want = _key(name.replace(" ", ""))
        n = len(name.split())
        for j in sorted({max(1, n - 1), n, n + 1}):
            if j > len(words):
                continue
            got = _key("".join(words[:j]))
            r = difflib.SequenceMatcher(None, want, got).ratio()
            if r >= 0.8 and r > best[2]:
                best = (j, name, r)
    return best[0], best[1]


# ---- the message itself
def to_wav(pcm, rate):
    """A WAV in a bytearray (so it can be wiped): the 44-byte header, then the samples."""
    import struct
    n = len(pcm)
    out = bytearray(struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + n, b"WAVE", b"fmt ", 16, 1, 1, rate,
                                rate * 2, 2, 16, b"data", n))
    out += pcm
    return out


def send(host, port, sender, text, wav=None, timeout=15):
    """Deliver a message; True when the other Assistant took it."""
    req = urllib.request.Request("http://%s:%d/api/message" % (_host(host), port), data=wav if wav else b"", method="POST",
                                 headers={"Content-Type": "audio/wav" if wav else "application/octet-stream",
                                          "X-From": urllib.parse.quote(sender or ""),
                                          "X-Port": str(PORT),
                                          "X-Text": urllib.parse.quote(text or "")})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status == 200
    except OSError as e:
        log("relay: sending to", host, "failed:", e)
        return False


# how long the other Assistant takes to play a message, after it has taken it: it pauses Kodi,
# chimes and says "Message from <sender>" before the message (seen on a Pi 4: the intro began 4 s
# after sending), then a margin
LEAD_SECONDS = 5.5
MARGIN_SECONDS = 2.0
WORDS_PER_SECOND = 2.5          # a typed message, read out by the other Assistant's voice


def play_seconds(text, wav=None):
    """About how long, from sending, the other Assistant will be playing this message."""
    body = (len(wav) - 44) / 2 / 16000 if wav else len((text or "").split()) / WORDS_PER_SECOND
    return LEAD_SECONDS + body + MARGIN_SECONDS


def tell(rest, sender, recording=None, words=None, on_sent=None):
    """'tell <rest>': find the Assistant named at the start of rest and give it the message. rest is
    the text after 'tell'; recording is (pcm, rate) of the whole request, words Whisper's
    [(word, start, end)] for it (to cut the message out). Returns what to say."""
    toks = rest.split()
    plain = [t.strip(",.!?:;").lower() for t in toks]
    names = {v["name"] for v in known().values()}
    n, name = match_name(plain, names)
    online = None
    if not name:
        online = scan()
        for v in online.values():
            names.add(v[0])
        n, name = match_name(plain, names)
    if not name:
        log("relay: no assistant called", " ".join(plain[:3]), "among", sorted(names))
        return "I cannot find that assistant."
    if name.lower() == (sender or "").lower():
        return "That's me."
    message = " ".join(toks[n:]).strip(" ,:")
    if not message:
        return "What's the message for %s? Say it all at once, like: tell %s dinner is ready." % (name, name)
    hit = (online or {}).get(name.lower()) or find(name)
    if not hit:
        return "%s is offline." % name
    name, host, port = hit
    remember(name, host, port)
    wav = None
    if recording and words:
        span = _message_start(words, message)
        if span is not None:
            pcm, rate = recording
            part = cut_at(pcm, rate, *span)
            wav = Held(to_wav(part, rate), "the message to %s" % name)
            wipe_bytes(part)
    secs = play_seconds(message, wav.buf if wav else None)
    log("relay: to %s at %s: %r (%s)" % (name, host, message, "recording %d bytes" % len(wav) if wav else "text"))
    try:
        ok = send(host, port, sender, message, wav.buf if wav else None)
    finally:
        if wav is not None:
            wav.done()                  # sent (or not): wiped 15 s from now
    if ok:
        if on_sent is not None:
            on_sent(secs)
        return "Sent to %s." % name
    return "%s didn't take the message." % name


def _message_start(words, message):
    """When the message begins in the recording: where its own first words are in Whisper's word
    list (the name before them is written differently from one pass to the next: "La Casa",
    "LaCarsha", "the carcer"), or None."""
    import difflib
    msg = [_key(w) for w in message.split()][:3]
    keys = [_key(w) for w, _s, _e in words]
    if not msg:
        return None
    for i in range(1, len(keys)):
        got = keys[i:i + len(msg)]
        if len(got) < len(msg):
            break
        r = sum(difflib.SequenceMatcher(None, a, b).ratio() for a, b in zip(msg, got)) / len(msg)
        if r >= 0.7:
            return words[i - 1][2], words[i][1]
    return None


def cut_at(pcm, rate, after, before):
    """The recording from the quietest moment between two words on: Whisper's word times are loose,
    so the cut goes where the sound is lowest, from the earlier word's end (never before it) to a
    little after the next word's start."""
    import numpy as np
    a = np.frombuffer(pcm, np.int16).astype(np.float32)
    frame = int(0.02 * rate)
    lo, hi = int(max(0.0, after) * rate), int(min(len(a) / rate, before + 0.12) * rate)
    best, at = None, int(before * rate)
    for i in range(lo, max(lo + 1, hi - frame), frame // 2):
        e = float(np.mean(a[i:i + frame] ** 2)) if i + frame <= len(a) else None
        if e is not None and (best is None or e < best):
            best, at = e, i + frame // 2
    return bytearray(memoryview(pcm)[at * 2:])
