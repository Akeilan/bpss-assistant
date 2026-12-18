"""Messages between Assistants (relay.py) against a stand-in Assistant on a local port: an unknown
name is "cannot find", a name met before but gone is "offline", a found one gets the message (the
recording cut where the message starts, or the words), both sides remember each other, and the
name matches however Whisper spells it. No network scan, no sound.
Run: python3 tests/test_relay.py"""
import json
import os
import sys
import tempfile
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer

os.environ["BPSS_ASSISTANT_DATA"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from bpss_assistant import relay  # noqa: E402

got = []


class LaCasa(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        body = json.dumps({"assistant": "BPSS Assistant", "name": "La Casa"}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        got.append((urllib.parse.unquote(self.headers["X-From"]), urllib.parse.unquote(self.headers["X-Text"]),
                    self.rfile.read(n), self.headers.get("X-Port")))
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")


srv = HTTPServer(("127.0.0.1", 0), LaCasa)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
relay.scan = lambda want=None: {}           # no scan of the real network in a test

fails = 0


def check(what, ok, val=""):
    global fails
    fails += not ok
    print("%s  %s %s" % ("ok  " if ok else "FAIL", what, val))


r = relay.tell("La Casa dinner is ready", "Jeeves")
check("never met: cannot find", r == "I cannot find that assistant.", repr(r))
relay.remember("La Casa", "127.0.0.1", port)
r = relay.tell("Lacasa, dinner is ready", "Jeeves")
check("met, there: sent (typed)", r == "Sent to La Casa." and got[-1][:2] == ("Jeeves", "dinner is ready"), repr(r))
check("sender gives its port", got[-1][3] == str(relay.PORT))

# a recording: "tell la casa" then a gap, then the message; the word times as Whisper gives them
import numpy as np  # noqa: E402
R = 16000
tone = lambda s: (np.sin(np.arange(int(s * R)) * 0.2) * 8000).astype(np.int16)    # noqa: E731
pcm = np.concatenate([tone(1.0), np.zeros(int(0.3 * R), np.int16), tone(1.2)]).tobytes()
words = [("Tell", 0.0, 0.3), ("LaCarsha,", 0.3, 0.95), ("dinner", 1.35, 1.7), ("is", 1.7, 1.9), ("ready.", 1.9, 2.3)]
quiet = []
r = relay.tell("La Casa, dinner is ready.", "Jeeves", (pcm, R), words, on_sent=quiet.append)
wav = got[-1][2]
check("recording sent as WAV", r == "Sent to La Casa." and wav[:4] == b"RIFF", repr(r))
secs = (len(wav) - 44) / 2 / R
check("cut in the gap before the message", 1.2 <= secs <= 1.55, "%.2fs" % secs)
want = relay.LEAD_SECONDS + secs + relay.MARGIN_SECONDS
check("own name ignored while it plays there", len(quiet) == 1 and abs(quiet[0] - want) < 0.01,
      "%s s (intro %.1f + message %.2f + margin %.1f)" % (quiet and round(quiet[0], 2), relay.LEAD_SECONDS, secs, relay.MARGIN_SECONDS))
check("message start found though the name is misspelt", relay._message_start(words, "dinner is ready.") == (0.95, 1.35))

r = relay.tell("La Casa", "Jeeves")
check("no message: asks for it", r.startswith("What's the message for La Casa?"), repr(r))
srv.shutdown()
srv.server_close()
r = relay.tell("La Casa, dinner is ready", "Jeeves", on_sent=quiet.append)
check("not sent: no window", len(quiet) == 1)
check("met, gone: offline", r == "La Casa is offline.", repr(r))
check("matches 'la kasa'", relay.match_name(["la", "kasa", "dinner"], ["La Casa"]) == (2, "La Casa"))
check("doesn't match 'lagos'", relay.match_name(["lagos", "is"], ["La Casa"])[1] is None)
print("%d failed" % fails)
sys.exit(1 if fails else 0)
