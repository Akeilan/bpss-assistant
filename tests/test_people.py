"""Messages for people and places (users.py, relay.py): two stand-in Assistants on local ports, each
with its own users and locations. "tell Lara ..." reaches only the one Lara uses, "tell the kids'
rooms ..." both rooms, "tell everyone ..." every one, and one that's gone is "offline"; the sender's
own names are "That's me."; the receivers learn the sender's names; "Telecosa" is "tell La Casa".
No network scan, no sound. Run: python3 tests/test_people.py"""
import json
import os
import sys
import tempfile
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

os.environ["BPSS_ASSISTANT_DATA"] = tempfile.mkdtemp()
os.environ["BPSS_ASSISTANT_CONFIG"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from bpss_assistant import brain, relay, store, users  # noqa: E402

fails = 0


def check(what, ok, val=""):
    global fails
    fails += not ok
    print("%s  %s %s" % ("ok  " if ok else "FAIL", what, val))


# ---- the list itself
check("a new setup: everyone, everywhere", users.load() == [["everyone", "everywhere"]])
users.ensure()
check("written on first start", os.path.exists(users.path()))
rows = users.parse("Ron, Dad\n\nLara,lara, Lala\n")
check("one person a line, repeats left out", rows == [["Ron", "Dad"], ["Lara", "Lala"]], rows)
check("locations from one field", users.parse_places("Lara's room, Kids' rooms") == ["Lara's room", "Kids' rooms"])
users.save([["Ron", "Dad"], ["everyone", "everywhere"]])
check("saved and read back", users.load() == [["Ron", "Dad"], ["everyone", "everywhere"]])

# ---- two Assistants in the house
inbox = {}
busy = set()


def stand_in(name, who, places):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            body = json.dumps({"assistant": "BPSS Assistant", "name": name, "users": who, "places": places}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            self.rfile.read(n)
            if name in busy:                    # its speaker is taken: it says so, takes nothing
                self.send_response(503)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")
                return
            q = lambda h: urllib.parse.unquote(self.headers.get(h) or "")   # noqa: E731
            inbox.setdefault(name, []).append({"from": q("X-From"), "text": q("X-Text"), "to": q("X-To"),
                                               "users": json.loads(q("X-Users") or "null"),
                                               "places": json.loads(q("X-Places") or "null")})
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")
    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


casa = stand_in("La Casa", ["Lara", "Lala", "everyone", "everywhere"], ["Lara's room", "Kids' rooms"])
kitchen = stand_in("Kitchen", ["Mum", "everyone", "everywhere"], ["Kitchen", "Kids' rooms"])
live = {"la casa": casa, "kitchen": kitchen}


def fake_scan(want=None):
    """The home network, as the real scan would see it: whoever answers, remembered with their names."""
    found = {}
    for srv in list(live.values()):
        got = relay.hello("127.0.0.1", srv.server_address[1])
        if got:
            found[got[0].lower()] = (got[0], "127.0.0.1", srv.server_address[1])
            relay.remember(got[0], "127.0.0.1", srv.server_address[1], got[1], got[2])
    return found


relay.scan = fake_scan
MINE, PLACES = ["Ron", "Dad", "everyone", "everywhere"], ["Office"]


def tell(text, announce=False):
    inbox.clear()
    return relay.tell(text, "Jeeves", mine=MINE, places=PLACES, announce=announce)


r = tell("Lara, dinner is ready")
check("for a person: found by asking the network, named by the person", r == "Sent to Lara." and list(inbox) == ["La Casa"], repr(r))
check("the receiver hears who it's for", inbox.get("La Casa", [{}])[0].get("to") == "Lara")
check("the sender's names go with it", inbox["La Casa"][0]["users"] == MINE and inbox["La Casa"][0]["places"] == PLACES)
check("users and locations remembered", relay.known()["kitchen"]["places"] == ["Kitchen", "Kids' rooms"])
r = tell("the kids' rooms, bedtime in five minutes")
check("a place two Assistants share: both, named by the place", r == "Sent to Kids' rooms." and sorted(inbox) == ["Kitchen", "La Casa"], repr(r))
r = tell("kids rooms bedtime")
check("as Whisper may write it", sorted(inbox) == ["Kitchen", "La Casa"], repr(r))
r = tell("La Casa, hello")
check("an Assistant by its own name: no 'for'", r == "Sent to La Casa." and inbox["La Casa"][0]["to"] == "", repr(r))
r = tell("Mum the kettle's on")
check("another person", r == "Sent to Mum." and list(inbox) == ["Kitchen"], repr(r))
r = tell("everyone, we're leaving")
check("everyone: every Assistant, not this one", r == "Sent to everyone." and sorted(inbox) == ["Kitchen", "La Casa"], repr(r))
r = tell("everywhere, time for bed", announce=True)
check("announce everywhere", r == "Announced everywhere." and sorted(inbox) == ["Kitchen", "La Casa"], repr(r))
r = tell("the kids' rooms, lights out", announce=True)
check("announce to a place", r == "Announced to Kids' rooms." and sorted(inbox) == ["Kitchen", "La Casa"], repr(r))
r = tell("dinner is ready", announce=True)
check("announce, nobody named: every Assistant", r == "Announced everywhere." and sorted(inbox) == ["Kitchen", "La Casa"]
      and inbox["Kitchen"][0]["text"] == "dinner is ready", repr(r))
r = tell("", announce=True)
check("announce, no words: asks", r.startswith("What's the announcement?"), repr(r))
r = tell("La Casa, hello", announce=True)
check("announce on one Assistant by its name", r == "Announced on La Casa.", repr(r))
busy.add("La Casa")
r = tell("everyone, we're leaving")
check("one's speaker busy: not counted as sent", r == "Sent to everyone. La Casa couldn't play it: its speaker is busy.", repr(r))
r = tell("Lara, dinner")
check("the only one busy: no 'sent'", r == "La Casa couldn't play it: its speaker is busy.", repr(r))
busy.clear()
r = tell("Dad dinner is ready")
check("this one's own user: that's me", r == "That's me.", repr(r))
r = tell("Office hello")
check("this one's own location: that's me", r == "That's me.", repr(r))
r = tell("Bob hello")
check("nobody called that", r == "I cannot find that assistant.", repr(r))
r = tell("Lara")
check("no message: asks for it", r.startswith("What's the message for Lara?"), repr(r))

del live["kitchen"]
kitchen.shutdown()
kitchen.server_close()
r = tell("everyone, we're leaving")
check("one gone: sent to the rest, the other offline", r == "Sent to everyone. Kitchen is offline.", repr(r))
r = tell("Mum the kettle's on")
check("only one with that person, and gone: offline", r == "Kitchen is offline.", repr(r))

# ---- "tell" run into the name
names = [v[0] for v in relay.targets("Jeeves", MINE, PLACES).values()]
for heard, want in (("Telecosa, it's time to go.", "La Casa, it's time to go."),
                    ("Tellacasa it's time to go", "La Casa it's time to go"),
                    ("Tellara, dinner.", "Lara, dinner."),
                    ("Telephone the plumber.", None),
                    ("Television off.", None),
                    ("Tell everyone hi.", None)):
    got = relay.unjoin(heard, names)
    check("unjoin %r" % heard, got == want, repr(got))


class Mute:
    def chime(self, w): pass
    def say(self, t): pass
    def stop(self): pass
    def ready(self): pass


s = store.Settings()
s.update(name="Jeeves")
b = brain.Brain(s, store.Items(), Mute(), on_alert=lambda a, on: None)
passed = []
b.on_tell = lambda rest, announce=False: passed.append((rest, announce)) or "Sent."
b.unjoin_tell = lambda text: relay.unjoin(text, names)
r = b.handle("Telecosa, it's time to go.")
check("the brain passes it on", passed == [("La Casa, it's time to go.", False)], repr((r, passed)))
passed.clear()
r = b.handle("Jeeves, announce everywhere, go to bed.")
check("announce reaches the relay as one", passed == [("everywhere, go to bed.", True)], repr((r, passed)))
for heard, want in (("Announced to the kids' rooms, lights out.", "the kids' rooms, lights out."),
                    ("Make an announcement: dinner is ready.", "dinner is ready.")):
    passed.clear()
    b.handle(heard)
    check("announce as %r" % heard, passed == [(want, True)], repr(passed))
passed.clear()
r = b.handle("What was announced today?")
check("not every 'announced' is one", passed == [], repr((r, passed)))
r = b.handle("Telephone the plumber about the sink.")
check("and still says sorry to the rest", "can't help" in str(r), repr(r))

casa.shutdown()
print("%d failed" % fails)
sys.exit(1 if fails else 0)
