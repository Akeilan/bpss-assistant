"""Messages between Assistants on the home network: "Jeeves, tell La Casa dinner is ready."

Finding one: every Assistant (on a desktop or a Kodi box) listens on port 8765, or when something
else on its machine has that port, on the first free one of the fallbacks 8766 and 8767 (web.py),
and answers GET /api/hello there with its name. The sender asks the address and port where it last
found that name first, then that address on the other ports, then every address of its home
network(s) on all three ports at once (at most a /24 around each of its own addresses).

The ones found are remembered (assistants.json in the data folder), so a name it has met before but
can't find now is "offline", and a name it never met is one it "cannot find". An Assistant that
receives a message remembers its sender the same way.

The message is the speaker's own voice: the part of the request after the name, cut out of the
recording with Whisper's word times, sent as WAV in the request body (POST /api/message), with the
words as text beside it. It lives in memory only, on both sides, and is never written down: each
machine wipes it 15 seconds after it's done with it (sent, or played; held.py). A typed
request (no recording) is sent as text, and read out by the other Assistant's voice.

A message can also be for a person: each Assistant has its expected users (users.py, "Ron,Dad"),
given in /api/hello and with each message it sends. "tell Dad ..." goes to every Assistant that has
Dad among its users, "tell everyone ..." to every one that keeps the default "everyone". Its
locations ("Lara's room, Kids' rooms", in its settings) work the same way: "tell the kids' rooms ..."."""
import concurrent.futures
import difflib
import ipaddress
import json
import os
import re
import subprocess
import threading
import time
import urllib.parse
import urllib.error
import urllib.request

from . import data_dir, users
from .held import Held, wipe_bytes
from .hearing import _key, log

PORTS = (8765, 8766, 8767)     # 8765 first; the other two when something else has it
PORT = PORTS[0]
MY_PORT = None                  # the one this Assistant listens on (web.serve), told to whoever it sends to
PROBE_TIMEOUT = 0.8
LOCK = threading.Lock()


# ---- who's known
def _path():
    return os.path.join(data_dir(), "assistants.json")


def known():
    """{lower name: {name, host, port, seen, users, places}} of every Assistant found before."""
    try:
        with open(_path(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def remember(name, host, port, who=None, places=None):
    """Note where an Assistant is, and its users and locations when given (kept as they were when not)."""
    with LOCK:
        k = known()
        old = k.get(name.lower()) or {}
        k[name.lower()] = {"name": name, "host": host, "port": port, "seen": time.time(),
                           "users": _clean(who) if who is not None else old.get("users", []),
                           "places": _clean(places) if places is not None else old.get("places", [])}
        tmp = _path() + ".new"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(k, f, indent=1, sort_keys=True)
        os.replace(tmp, _path())


def _clean(who):
    out = []
    for n in who or []:
        if isinstance(n, str) and n.strip() and len(out) < 200:
            out.append(" ".join(n.split())[:40])
    return out


# ---- finding them
def hello(host, port=PORT, timeout=PROBE_TIMEOUT):
    """(name, users, locations) of the Assistant at host, or None."""
    try:
        with urllib.request.urlopen("http://%s:%d/api/hello" % (_host(host), port), timeout=timeout) as r:
            d = json.loads(r.read(16384).decode("utf-8"))
    except (OSError, ValueError):
        return None
    name = d.get("name") if isinstance(d, dict) and d.get("assistant") == "BPSS Assistant" else None
    if not (isinstance(name, str) and name.strip()):
        return None
    lists = [_clean(d.get(k) if isinstance(d.get(k), list) else []) for k in ("users", "places")]
    return (name.strip(), *lists)


def _host(h):
    return "[%s]" % h if ":" in h else h


def own_networks():
    """The home networks this machine is on, each at most a /24 around its own address."""
    nets = []
    try:
        out = subprocess.run(["ip", "-j", "-4", "addr"], capture_output=True, text=True, timeout=5).stdout
        for a in json.loads(out):
            if a.get("ifname", "").startswith(SKIP):
                continue
            for i in a.get("addr_info") or []:
                ip = ipaddress.ip_address(i["local"])
                if not ip.is_private or ip.is_loopback:
                    continue
                net = ipaddress.ip_network("%s/%d" % (ip, max(24, int(i.get("prefixlen", 24)))), strict=False)
                nets.append((ip, net))
    except (OSError, ValueError, KeyError):
        pass
    if not nets:                # no `ip` (the Kodi box's container): ask the kernel for each interface
        nets = _ioctl_networks()
    return nets


# not the home network: loopback, containers' bridges, and VPNs (WireGuard, OpenVPN, Tailscale,
# ZeroTier, PPP and the like)
SKIP = ("lo", "docker", "br-", "veth", "virbr", "wg", "tun", "tap", "tailscale", "zt", "ppp", "nordlynx",
        "proton", "ipsec", "vti", "gre", "sit", "ip6tnl")


def lan_networks():
    """Every network this machine is on through a home-network interface (VPNs, tunnels and
    bridges skipped, as for the scan), each at its real size (its netmask), IPv4 and IPv6. Who may
    talk to this Assistant (web.home_network). Asked of the system at most every 30 seconds."""
    with _LAN_LOCK:
        when, nets = _LAN
        if nets is not None and time.monotonic() - when < 30:
            return nets
    nets = []
    try:
        out = subprocess.run(["ip", "-j", "addr"], capture_output=True, text=True, timeout=5).stdout
        for a in json.loads(out):
            if a.get("ifname", "").startswith(SKIP):
                continue
            for i in a.get("addr_info") or []:
                net = ipaddress.ip_network("%s/%d" % (i["local"], int(i["prefixlen"])), strict=False)
                if not net.is_loopback:
                    nets.append(net)
    except (OSError, ValueError, KeyError, TypeError):
        nets = []
    if not nets:                # no `ip` (the Kodi box's container): the kernel's own lists
        nets = [ipaddress.ip_network("%s/%d" % (ip, net.prefixlen), strict=False)
                for ip, net in _ioctl_networks(clamp=False)] + _proc_v6_networks()
    with _LAN_LOCK:
        _LAN[:] = [time.monotonic(), nets]
    return nets


_LAN_LOCK = threading.Lock()
_LAN = [0.0, None]


def _proc_v6_networks():
    """The IPv6 networks of the home-network interfaces, from /proc/net/if_inet6."""
    nets = []
    try:
        with open("/proc/net/if_inet6", encoding="ascii") as f:
            for line in f:
                parts = line.split()
                if len(parts) < 6 or parts[5].startswith(SKIP):
                    continue
                addr = ipaddress.IPv6Address(bytes.fromhex(parts[0]))
                net = ipaddress.ip_network("%s/%d" % (addr, int(parts[2], 16)), strict=False)
                if not net.is_loopback:
                    nets.append(net)
    except (OSError, ValueError):
        pass
    return nets


def _ioctl_networks(clamp=True):
    """own_networks() without the `ip` command: each interface's IPv4 address and netmask, from
    the kernel (Linux ioctls); tunnels and bridges skipped, as there. clamp: at most a /24."""
    import fcntl
    import socket
    import struct
    nets = []
    try:
        names = [n for _i, n in socket.if_nameindex()]
    except OSError:
        return nets
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for name in names:
            if name.startswith(SKIP):
                continue
            req = struct.pack("256s", name.encode()[:15])
            try:
                addr = socket.inet_ntoa(fcntl.ioctl(s.fileno(), 0x8915, req)[20:24])     # SIOCGIFADDR
                mask = socket.inet_ntoa(fcntl.ioctl(s.fileno(), 0x891b, req)[20:24])     # SIOCGIFNETMASK
                ip = ipaddress.ip_address(addr)
                prefix = ipaddress.ip_network("0.0.0.0/%s" % mask).prefixlen
            except (OSError, ValueError):
                continue                # no IPv4 address on it
            if not clamp and not ip.is_loopback:
                nets.append((ip, ipaddress.ip_network("%s/%d" % (ip, prefix), strict=False)))
            elif ip.is_private and not ip.is_loopback:
                nets.append((ip, ipaddress.ip_network("%s/%d" % (ip, max(24, prefix)), strict=False)))
    return nets


def scan(want=None):
    """{lower name: (name, host, port)} of the Assistants answering on the home network, on any of
    PORTS, each one remembered with its users. With want (a lower name), it stops as soon as that
    one answers."""
    found = {}
    asks = []
    for ip, net in own_networks():
        asks += [(str(h), p) for h in net.hosts() if h != ip for p in PORTS]
    stop = threading.Event()
    lock = threading.Lock()

    def ask(hp):
        if stop.is_set():
            return
        h, p = hp
        got = hello(h, p)
        if got:
            n, who, places = got
            with lock:
                first = n.lower() not in found
                if first:
                    found[n.lower()] = (n, h, p)
            if first:
                remember(n, h, p, who, places)
            if want and n.lower() == want:
                stop.set()
    with concurrent.futures.ThreadPoolExecutor(max_workers=64 * len(PORTS)) as ex:
        list(ex.map(ask, asks))
    return found


def find(name):
    """(name, host, port) of the named Assistant on the home network now, or None. Where it was
    last seen is asked first."""
    want = name.lower()
    k = known().get(want)
    if k:
        last = k.get("port", PORT)
        for p in [last] + [p for p in PORTS if p != last]:      # where it was, then its other ports
            got = hello(k["host"], p)
            if got and got[0].lower() == want:
                remember(got[0], k["host"], p, got[1], got[2])
                return got[0], k["host"], p
    return scan(want).get(want)


def targets(me="", mine=None, places=()):
    """{lower name: (name as written, {lower assistant name, ...})}: every name a message can be
    for, assistants' own names, their users and their locations, this one's ("" for this
    Assistant) included."""
    t = {}

    def add(n, who):
        t.setdefault(n.lower(), (n, set()))[1].add(who)
    for k, v in known().items():
        if k == me.lower():
            continue
        add(v["name"], k)
        for u in (v.get("users") or []) + (v.get("places") or []):
            add(u, k)
    if me:
        add(me, "")
        for u in list(users.names() if mine is None else mine) + list(places or ()):
            add(u, "")
    return t


def _skeleton(w):
    return re.sub(r"(.)\1+", r"\1", re.sub(r"[aeiou]", "", _key(w)))


def unjoin(text, names):
    """"Telecosa, it's time to go." -> "La Casa, it's time to go.": Whisper sometimes runs "tell"
    into the name after it. The first word (or two) must sound like "tell" and the name together,
    down to the same consonants, so "telephone" isn't "tell everyone". None when it isn't one."""
    words = re.findall(r"[\w']+", text or "")
    for j in (1, 2):
        if len(words) <= j:
            break
        w = "".join(words[:j])
        if not _key(w).startswith("tel") or words[0].lower() in ("tell", "tells", "telling", "told"):
            continue
        for name in sorted(names, key=len, reverse=True):
            want = "tel" + name.replace(" ", "")
            if _skeleton(want) == _skeleton(w) and difflib.SequenceMatcher(None, _key(want), _key(w)).ratio() >= 0.7:
                m = re.match(r"^\W*" + r"\W+".join([r"[\w']+"] * j) + r"(\W*.*)$", text, re.S)
                return name + (m.group(1) if m else "")
    return None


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


def send(host, port, sender, text, wav=None, timeout=35, to="", mine=None, places=()):
    """Deliver a message: "ok" when the other Assistant is playing it, "busy" when it couldn't get
    its speaker, "failed" otherwise. to is the person or place it's for (when it isn't for the
    Assistant itself); this one's users and locations go with it, so the other learns them."""
    req = urllib.request.Request("http://%s:%d/api/message" % (_host(host), port), data=wav if wav else b"", method="POST",
                                 headers={"Content-Type": "audio/wav" if wav else "application/octet-stream",
                                          "X-From": urllib.parse.quote(sender or ""),
                                          "X-Port": str(MY_PORT or PORT),
                                          "X-To": urllib.parse.quote(to or ""),
                                          "X-Users": urllib.parse.quote(json.dumps(users.names() if mine is None else mine)),
                                          "X-Places": urllib.parse.quote(json.dumps(list(places or ()))),
                                          "X-Text": urllib.parse.quote(text or "")})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return "ok" if r.status == 200 else "failed"
    except urllib.error.HTTPError as e:
        log("relay: sending to", host, "refused:", e.code)
        return "busy" if e.code == 503 else "failed"
    except OSError as e:
        log("relay: sending to", host, "failed:", e)
        return "failed"


# how long the other Assistant takes to play a message, after it has taken it: it pauses Kodi,
# chimes and says "Message." before the message (seen on a Pi 4: the intro began 4 s
# after sending), then a margin
LEAD_SECONDS = 5.5
MARGIN_SECONDS = 2.0
WORDS_PER_SECOND = 2.5          # a typed message, read out by the other Assistant's voice


def play_seconds(text, wav=None):
    """About how long, from sending, the other Assistant will be playing this message."""
    body = (len(wav) - 44) / 2 / 16000 if wav else len((text or "").split()) / WORDS_PER_SECOND
    return LEAD_SECONDS + body + MARGIN_SECONDS


def _and(names):
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def tell(rest, sender, recording=None, words=None, on_sent=None, mine=None, places=(), announce=False):
    """'tell <rest>': find who's named at the start of rest (an Assistant, or one of the users of
    one or more Assistants) and give each of those Assistants the message. rest is the text after
    'tell'; recording is (pcm, rate) of the whole request, words Whisper's [(word, start, end)] for
    it (to cut the message out). mine is this Assistant's users (users.csv), places its locations.
    announce: "announce ..." with no one named at the start goes everywhere (every Assistant found).
    Returns what to say."""
    toks = rest.split()
    if len(toks) > 1 and toks[0].lower() in ("the", "in"):      # "tell the kids' rooms ..."
        toks = toks[1:]
    plain = [t.strip(",.!?:;").lower() for t in toks]
    mine = users.names() if mine is None else mine
    online = None

    def pick():
        t = targets(sender or "", mine, places)
        n, name = match_name(plain, [v[0] for v in t.values()])
        return n, name, (t[name.lower()][1] if name else set())
    n, name, holders = pick()
    everywhere = False
    if announce and not name:
        online = scan()
        n, name, holders = pick()
        if not name:                    # "announce dinner's ready": to every Assistant there is
            everywhere = True
            n, name = 0, "everywhere"
            holders = set(online) - {(sender or "").lower()}
    # nobody known by that name, or only this one so far, or everyone: ask the home network
    if not everywhere and online is None and (not name or not (holders - {""})
                                              or name.lower() in {d.lower() for d in users.DEFAULT[0]}):
        online = scan()
        n, name, holders = pick()
    if not name:
        log("relay: nobody called", " ".join(plain[:3]), "among", sorted(v[0] for v in targets(sender or "", mine, places).values()))
        return "I cannot find that assistant."
    others = sorted(holders - {""})
    if not others:
        return "I can't find any other assistant." if everywhere else "That's me."
    message = " ".join(toks[n:]).strip(" ,:")
    if not message:
        if announce:
            return "What's the announcement? Say it all at once, like: announce everywhere, dinner is ready."
        return "What's the message for %s? Say it all at once, like: tell %s dinner is ready." % (name, name)
    reg = known()
    for_person = not (len(others) == 1 and others[0] == name.lower())
    hits, offline = [], []
    for k in others:
        disp = reg.get(k, {}).get("name", k)
        hit = (online or {}).get(k) or (None if online is not None else find(disp))
        (hits.append(hit) if hit else offline.append(disp))
    wav = None
    if hits and recording and words:
        span = _message_start(words, message)
        if span is not None:
            pcm, rate = recording
            part = cut_at(pcm, rate, *span)
            wav = Held(to_wav(part, rate), "the message for %s" % name)
            wipe_bytes(part)
    secs = play_seconds(message, wav.buf if wav else None)
    outcome = {}

    def one(hit):
        a, host, port = hit
        log("relay: for %s, to %s at %s: %r (%s)" % (name, a, host, message, "recording %d bytes" % len(wav) if wav else "text"))
        outcome[a] = send(host, port, sender, message, wav.buf if wav else None,
                          to=name if for_person else "", mine=mine, places=places)
    try:
        threads = [threading.Thread(target=one, args=(h,), daemon=True) for h in hits]    # all at once
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    finally:
        if wav is not None:
            wav.done()                  # sent (or not): wiped 15 s from now
    sent = sorted(a for a, r in outcome.items() if r == "ok")
    busy = sorted(a for a, r in outcome.items() if r == "busy")
    refused = sorted(a for a, r in outcome.items() if r == "failed")
    if sent and on_sent is not None:
        on_sent(secs)
    say = []
    if sent:
        # named by who it was for: "Sent to everyone." covers however many Assistants that is
        if for_person:
            what = ("to " if announce and name.lower() != "everywhere" else "") + name
        else:
            what = ("on " if announce else "") + _and(sent)
        say.append("%s %s." % ("Announced" if announce else "Sent to", what))
    if busy:
        say.append("%s couldn't play it: %s speaker is busy." % (_and(busy), "its" if len(busy) == 1 else "their"))
    if offline:
        say.append("%s %s offline." % (_and(offline), "is" if len(offline) == 1 else "are"))
    if refused:
        say.append("%s didn't take the message." % _and(refused))
    return " ".join(say)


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
