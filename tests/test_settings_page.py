"""Saving the settings page (web.py), over HTTP on loopback: a page from before an update, which
lacks the newer fields, leaves those settings alone; a field sent empty is cleared; unticked boxes
are off. Throwaway folders, no sound.
Run: python3 tests/test_settings_page.py"""
import os
import sys
import tempfile
import urllib.parse
import urllib.request

tmp = tempfile.mkdtemp()
os.environ["BPSS_ASSISTANT_DATA"] = os.path.join(tmp, "data")
os.environ["BPSS_ASSISTANT_CONFIG"] = os.path.join(tmp, "config")
for d in ("data", "config"):
    os.makedirs(os.path.join(tmp, d))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from bpss_assistant import users, web  # noqa: E402

fails = 0


def check(what, ok, val=""):
    global fails
    fails += not ok
    print("%s  %s %s" % ("ok  " if ok else "FAIL", what, val))


class Settings(dict):
    saves = 0

    def save(self):
        self.saves += 1


class App:
    settings = Settings()

    def settings_changed(self):
        pass


START = dict(name="Testy", voice="v1", volume=0.6, mic="m1", speaker="s1", sensitivity=0.8, snooze_minutes=5,
             chime=True, muted=False, locations=["Kids' rooms"], heard_as=["testee"])
web.main_page = lambda app, msg="": msg.encode()         # the page itself asks for the sound devices
app = App()
srv = web.Server(("::", 0), web.Handler)
srv.app, srv.api_only, srv.auth = app, False, web.Auth()
import threading  # noqa: E402
threading.Thread(target=srv.serve_forever, daemon=True).start()
cookie = "%s=%s" % (web.COOKIE, srv.auth.new_session())


def post(**fields):
    app.settings = Settings(START)
    users.save([["Ron", "Dad"], ["Chrissy"]])
    r = urllib.request.Request("http://127.0.0.1:%d/settings" % srv.server_address[1],
                               data=urllib.parse.urlencode(fields).encode(), headers={"Cookie": cookie})
    with urllib.request.urlopen(r, timeout=5) as a:
        return a.read().decode(), app.settings


who = [["Ron", "Dad"], ["Chrissy"]]
msg, s = post(name="Testy", voice="v2", volume="0.9", mic="m1", speaker="s1", sensitivity="0.8", snooze_minutes="5", chime="on")
check("old page: saved", "Saved" in msg and s.saves == 1, msg)
check("old page: what it sent is set", (s["voice"], s["volume"]) == ("v2", 0.9))
check("old page: users kept", users.load() == who, users.load())
check("old page: locations kept", s["locations"] == ["Kids' rooms"], s["locations"])

msg, s = post(name="Testy", chime="on")
check("only the name sent: the rest kept", dict(s) == START, dict(s))

msg, s = post(name="Testy", users="Ann, Mum\nBob", locations="Kitchen, Hall", mic="", speaker="")
check("current page: users and locations set", users.load() == [["Ann", "Mum"], ["Bob"]] and s["locations"] == ["Kitchen", "Hall"])
check("Default mic and speaker picked", (s["mic"], s["speaker"]) == ("", ""))
check("unticked chime is off", s["chime"] is False)

msg, s = post(name="Testy", users="", locations="", muted="on")
check("cleared locations are cleared", s["locations"] == [])
with open(users.path(), encoding="utf-8") as f:
    check("cleared users are cleared", f.read().strip() == "")
check("ticked mute is on", s["muted"] is True)

msg, s = post(name="Testy", volume="loud")
check("a bad number keeps the old one", s["volume"] == 0.6, s["volume"])

msg, s = post(name="Testy", volume="0,85")
check("comma decimal volume parses cleanly", s["volume"] == 0.85, s["volume"])

import http.client  # noqa: E402
for bad_cl in ("abc", "-1"):
    conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
    conn.putrequest("POST", "/settings")
    conn.putheader("Cookie", cookie)
    conn.putheader("Content-Type", "application/x-www-form-urlencoded")
    conn.putheader("Content-Length", bad_cl)
    conn.endheaders()
    resp = conn.getresponse()
    resp.read()
    check("bad Content-Length %r returns 400" % bad_cl, resp.status == 400, resp.status)
    conn.close()

srv.shutdown()
print("FAILED: %d" % fails if fails else "all ok")
sys.exit(1 if fails else 0)
