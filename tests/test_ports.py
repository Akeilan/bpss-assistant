"""Ports (web.py, relay.py): an Assistant listens on the first free port of relay.PORTS, a desktop
one serves only /api/hello and /api/message, and finding an Assistant tries every port: the scan
asks all of them, and a name last seen on one port is found again on another. Loopback only, on
ports chosen free for the test (not the real 8765-8767), in a throwaway data folder; no sound.
Run: python3 tests/test_ports.py"""
import ipaddress
import json
import os
import socket
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

tmp = tempfile.mkdtemp()
os.environ["BPSS_ASSISTANT_DATA"] = os.path.join(tmp, "data")
os.environ["BPSS_ASSISTANT_CONFIG"] = os.path.join(tmp, "config")
os.environ.pop("BPSS_ASSISTANT_WEB_PORT", None)
for d in ("data", "config"):
    os.makedirs(os.path.join(tmp, d))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from bpss_assistant import relay, web  # noqa: E402

fails = 0


def check(what, ok, val=""):
    global fails
    fails += not ok
    print("%s  %s %s" % ("ok  " if ok else "FAIL", what, val))


def free_ports(n):
    """n ports free right now, far from the real ones."""
    out = []
    while len(out) < n:
        s = socket.socket(socket.AF_INET6)
        s.bind(("::", 0))
        p = s.getsockname()[1]
        s.close()
        if p not in out and p not in relay.PORTS:
            out.append(p)
    return out


class Fake:
    """Just enough of an Assistant for the server: a name and a receive()."""
    def __init__(self, name):
        self.settings = {"name": name, "locations": []}
        self.got = []

    def receive(self, sender, text, wav=None, to=""):
        self.got.append((sender, text, to))
        if wav is not None:
            wav.done()
        return True


def get(port, path):
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=3) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""


a, b, c = free_ports(3)
relay.PORTS = (a, b, c)
relay.PORT = a

# 1. something else has the first port (bound on IPv4 only, as most programs do): the second one is taken
other = socket.socket(socket.AF_INET)
other.bind(("0.0.0.0", a))
other.listen(1)
jeeves = Fake("Jeeves")
srv = web.serve(jeeves, api_only=True)
check("first port busy: the next one is used", srv is not None and srv.server_address[1] == b,
      srv and srv.server_address[1])
check("its port is what it tells others", relay.MY_PORT == b, relay.MY_PORT)

# 2. desktop: only the two network calls
code, body = get(b, "/api/hello")
hello = json.loads(body or b"{}")
check("hello answered", code == 200 and hello.get("name") == "Jeeves" and hello.get("assistant") == "BPSS Assistant", code)
check("no settings page on a desktop", get(b, "/")[0] == 404)
check("no status on a desktop", get(b, "/api/status")[0] == 404)
req = urllib.request.Request("http://127.0.0.1:%d/setup" % b, data=b"password=xxxxxx", method="POST")
try:
    code = urllib.request.urlopen(req, timeout=3).status
except urllib.error.HTTPError as e:
    code = e.code
check("no password setup on a desktop", code == 404, code)
r = relay.send("127.0.0.1", b, "La Casa", "dinner is ready", mine=["everyone"])
check("a message is taken", r == "ok" and jeeves.got == [("La Casa", "dinner is ready", "")], r)
check("its sender is remembered", relay.known().get("la casa", {}).get("host") == "127.0.0.1")

# 3. all three busy: no server, and nothing breaks
held = []
for p in (b, c):
    s = socket.socket(socket.AF_INET)
    try:
        s.bind(("0.0.0.0", p))
        s.listen(1)
        held.append(s)
    except OSError:
        s.close()
none = web.serve(Fake("Nobody"), api_only=True)
check("no port free: None", none is None)
for s in held:
    s.close()

# 3b. without the `ip` command (the Kodi box's container) its own network is still found
real_run = relay.subprocess.run
with_ip = relay.own_networks()
relay.subprocess.run = lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("ip"))
without = relay.own_networks()
relay.subprocess.run = real_run
check("own network found without `ip`", bool(without) and without[0] in with_ip, "%s / %s" % (without, with_ip))

# 4. the scan asks every port: an Assistant on the third one is found
lacasa = Fake("La Casa")
relay.PORTS = (free_ports(1)[0], free_ports(1)[0], b)  # only the third has an Assistant (Jeeves's server)
relay.own_networks = lambda: [(ipaddress.ip_address("127.0.0.2"), ipaddress.ip_network("127.0.0.0/30"))]
found = relay.scan()
check("scan finds it on a fallback port", found.get("jeeves") == ("Jeeves", "127.0.0.1", b), found)
check("and remembers that port", relay.known()["jeeves"]["port"] == b)

# 5. known on one port, now on another: found there without a scan
relay.remember("Jeeves", "127.0.0.1", relay.PORTS[0])
relay.scan = lambda want=None: {}
check("moved port: found on the other", relay.find("Jeeves") == ("Jeeves", "127.0.0.1", b), relay.find("Jeeves"))
check("the new port remembered", relay.known()["jeeves"]["port"] == b)

srv.shutdown()
other.close()
print("FAILED: %d" % fails if fails else "all ok")
sys.exit(1 if fails else 0)
