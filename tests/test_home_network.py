"""Who may reach an Assistant (web.py, relay.py): only this machine and its own home network(s), the
subnets of its home-network interfaces at their real netmask, never a VPN's (wg0 and the like) nor
any other private range; an upload that goes quiet or drags on is dropped; only a few messages are
taken at once, and only a few wait to be played. The Kodi box's start script has no debug log.
Loopback only, on a port chosen free for the test, in throwaway folders; no sound.
Run: python3 tests/test_home_network.py"""
import ipaddress
import json
import os
import select
import socket
import sys
import tempfile
import threading
import time
import types

tmp = tempfile.mkdtemp()
os.environ["BPSS_ASSISTANT_DATA"] = os.path.join(tmp, "data")
os.environ["BPSS_ASSISTANT_CONFIG"] = os.path.join(tmp, "config")
for d in ("data", "config"):
    os.makedirs(os.path.join(tmp, d))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app"))
from bpss_assistant import held, relay, web  # noqa: E402

fails = 0


def check(what, ok, val=""):
    global fails
    fails += not ok
    print("%s  %s %s" % ("ok  " if ok else "FAIL", what, val))


# 1. the networks come from the home-network interfaces, at their own size; VPNs and bridges left out
IP = [{"ifname": "lo", "addr_info": [{"family": "inet", "local": "127.0.0.1", "prefixlen": 8}]},
      {"ifname": "eth0", "addr_info": [{"family": "inet", "local": "192.168.4.20", "prefixlen": 22},
                                       {"family": "inet6", "local": "fe80::1:2", "prefixlen": 64},
                                       {"family": "inet6", "local": "fd00:1::20", "prefixlen": 64}]},
      {"ifname": "wg0", "addr_info": [{"family": "inet", "local": "10.8.0.2", "prefixlen": 24}]},
      {"ifname": "tailscale0", "addr_info": [{"family": "inet", "local": "100.101.1.2", "prefixlen": 32}]},
      {"ifname": "docker0", "addr_info": [{"family": "inet", "local": "172.17.0.1", "prefixlen": 16}]}]
real_run = relay.subprocess.run
relay.subprocess.run = lambda *a, **k: types.SimpleNamespace(stdout=json.dumps(IP))
relay._LAN[:] = [0.0, None]
nets = relay.lan_networks()
relay.subprocess.run = real_run
check("home network at its real netmask", ipaddress.ip_network("192.168.4.0/22") in nets, nets)
check("its IPv6 networks too", ipaddress.ip_network("fd00:1::/64") in nets and ipaddress.ip_network("fe80::/64") in nets)
check("no VPN, bridge or loopback", not any(n.overlaps(ipaddress.ip_network(x)) for n in nets if n.version == 4
                                           for x in ("10.8.0.0/24", "100.101.1.2/32", "172.17.0.0/16", "127.0.0.0/8")), nets)

# 2. who is let in, against those networks
relay.lan_networks = lambda: nets
for addr, want in (("192.168.5.77", True), ("::ffff:192.168.7.1", True), ("127.0.0.1", True), ("::1", True),
                   ("fd00:1::99", True), ("fe80::9%eth0", True),
                   ("10.8.0.5", False), ("::ffff:10.8.0.5", False), ("172.16.3.4", False), ("192.168.8.1", False),
                   ("100.101.1.9", False), ("fe80::9%wg0", False), ("fd00:2::1", False), ("8.8.8.8", False),
                   ("nonsense", False)):
    check("%s %s" % (addr, "let in" if want else "refused"), web.home_network(addr) is want)

# 3. this machine's own networks, asked of the system (with `ip`, then without it, as in the Kodi box's container)
import importlib  # noqa: E402
fresh = importlib.reload(relay)
live = fresh.lan_networks()
fresh._LAN[:] = [0.0, None]
fresh.subprocess.run = lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("ip"))
bare = fresh.lan_networks()
fresh.subprocess.run = real_run
fresh._LAN[:] = [0.0, None]
v4 = lambda ns: sorted(str(n) for n in ns if n.version == 4)     # noqa: E731
check("own networks found, none of them loopback", live and not any(n.is_loopback for n in live), live)
check("the same IPv4 networks without `ip`", v4(bare) == v4(live), "%s / %s" % (v4(bare), v4(live)))

# 4. uploads: a quiet one is dropped, a slow one is cut off, and only MAX_RECEIVING at once
web.Handler.timeout = 1.0
web.MESSAGE_SECONDS = 2.5


class Fake:
    def __init__(self):
        self.settings = {"name": "La Casa", "locations": []}
        self.got = []

    def receive(self, sender, text, wav=None, to=""):
        self.got.append((sender, text))
        if wav is not None:
            wav.done(0)
        return True


fake = Fake()
srv = web.Server(("::", 0), web.Handler)
srv.app, srv.api_only, srv.auth = fake, True, None
threading.Thread(target=srv.serve_forever, daemon=True).start()
PORT = srv.server_address[1]


def start_upload(length=1000, first=b"RIFF"):
    s = socket.create_connection(("127.0.0.1", PORT), timeout=10)
    s.sendall(b"POST /api/message HTTP/1.1\r\nHost: x\r\nX-From: Jeeves\r\nContent-Length: %d\r\n\r\n" % length + first)
    return s


def status(s):
    data = b""
    try:
        while True:                     # the whole answer: the server closes when it's done
            k = s.recv(4096)
            if not k:
                break
            data += k
    except OSError:
        pass
    try:
        line = data.split(b"\r\n")[0]
        return int(line.split()[1]) if line else None
    except (OSError, IndexError, ValueError):
        return None


t = time.monotonic()
s = start_upload()
code = status(s)
s.close()
check("a quiet upload is dropped after the read timeout", code == 408 and time.monotonic() - t < 4, "%s after %.1fs" % (code, time.monotonic() - t))

s = start_upload()
t = time.monotonic()
try:
    for _ in range(12):
        if select.select([s], [], [], 0.4)[0]:
            break                       # it has answered
        s.sendall(b"x")                # never quiet for a whole second, but far too slow
except OSError:
    pass
code = status(s)
s.close()
check("a dragging upload is cut off", code == 408 and 2 < time.monotonic() - t < 4, "%s after %.1fs" % (code, time.monotonic() - t))

stalled = [start_upload() for _ in range(web.MAX_RECEIVING)]
time.sleep(0.3)
extra = start_upload()
t = time.monotonic()
code = status(extra)
check("one upload more than MAX_RECEIVING: busy at once", code == 503 and time.monotonic() - t < 0.8, code)
extra.close()
for s in stalled:
    status(s)
    s.close()
s = socket.create_connection(("127.0.0.1", PORT), timeout=10)
s.sendall(b"POST /api/message HTTP/1.1\r\nHost: x\r\nX-From: Jeeves\r\nX-Text: hi\r\nContent-Length: 0\r\n\r\n")
check("after them, a message is taken again", status(s) == 200 and fake.got[-1:] == [("Jeeves", "hi")], fake.got)
s.close()
s = start_upload(length=web.MAX_MESSAGE + 1, first=b"")
check("too big: refused", status(s) == 413)
s.close()
srv.shutdown()

# 5. messages waiting to be played: only held.MAX_WAITING, on either kind of Assistant
gate = threading.Event()
done_marks = []


class Wav:
    def done(self, after=None):
        done_marks.append(1)


def waiting_test(kind, receive):
    gate.clear()
    started = []

    def play(*a):
        if len(a) >= 6:                 # the headless one says when it has the speaker
            a[4]["ok"] = True
            a[5].set()
        started.append(1)
        gate.wait(10)
    me = types.SimpleNamespace(_waiting=held.Waiting(), _play_message=play)
    taken = [receive(me, "Jeeves", "hi %d" % i, None, "") for i in range(held.MAX_WAITING)]
    n = len(done_marks)
    refused = receive(me, "Jeeves", "one too many", Wav(), "")
    check("%s: %d waiting are taken" % (kind, held.MAX_WAITING), all(taken), taken)
    check("%s: one more is refused, its audio let go" % kind, refused is False and len(done_marks) == n + 1)
    gate.set()
    for _ in range(50):
        if me._waiting.n == 0:
            break
        time.sleep(0.05)
    gate.clear()
    check("%s: once played, messages are taken again" % kind, me._waiting.n == 0 and receive(me, "Jeeves", "again", None, ""))
    gate.set()


from bpss_assistant import headless  # noqa: E402
waiting_test("Kodi box", headless.Headless.receive)
try:
    from bpss_assistant import app as desktop
except (ImportError, ValueError) as e:      # no GTK here
    print("skip  desktop Assistant (%s)" % e)
else:
    waiting_test("desktop", desktop.AssistantApp.receive)

# 6. the Kodi box doesn't log what it does
with open(os.path.join(HERE, "..", "pi", "run.sh"), encoding="utf-8") as f:
    check("no debug log on the Kodi box", "BPSS_ASSISTANT_DEBUG" not in f.read())

print("FAILED: %d" % fails if fails else "all ok")
sys.exit(1 if fails else 0)
