"""The settings page of a headless Assistant (headless.py), served to browsers on the home network:
http://<box>:8765/. What it's listening for, the running timers and reminders (each can be
cancelled), the last things it heard, and every setting: name, voice, volume, microphone, speaker,
town for the weather, chime, snooze, sensitivity, mute. A request can be typed and is answered
aloud, as if it had been said.

Other Assistants on the home network find this one by GET /api/hello (its name) and leave messages
by POST /api/message (relay.py): those two need no password. A desktop Assistant (app.py) serves
only those two: its settings are in its own window.

The port is 8765, or the first free one of the fallbacks 8766 and 8767 when something else on the
machine has it (relay.PORTS); BPSS_ASSISTANT_WEB_PORT or --port picks one alone.

A password is set on the first visit; after that every page needs it. Only this machine and
addresses on its own home network(s) are served: the subnets of its home-network interfaces, never
a VPN's (relay.lan_networks). The password is kept only as a
salted PBKDF2 hash, sign-ins as hashes of random tokens, both in web.json beside the settings."""
import hashlib
import hmac
import html
import ipaddress
import json
import os
import secrets
import threading
import time
import urllib.parse
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import APP_NAME, VERSION, config_dir, hearing, speech, store, users, weather
from .hearing import log

PORT = int(os.environ.get("BPSS_ASSISTANT_WEB_PORT") or 0) or None     # one port alone, instead of relay.PORTS
COOKIE = "bpss_assistant"
SESSION_DAYS = 90
ITERATIONS = 200_000
MAX_MESSAGE = 4 * 1024 * 1024       # a minute of 16 kHz speech is 1.9 MB
READ_TIMEOUT = 15                   # seconds a connection may stay silent before it's dropped
MESSAGE_SECONDS = 30                # the most a message's upload may take, all told
MAX_RECEIVING = 3                   # messages being uploaded at once; more are refused (busy)

STATE_WORDS = {"loading": "Starting up…", "off": "Not listening", "wake": "Listening for its name",
               "command": "Taking a request", "thinking": "Thinking", "prompt": "Waiting for an answer"}


# ---- the password and sign-ins
class Auth:
    def __init__(self):
        self.path = os.path.join(config_dir(), "web.json")
        self.lock = threading.Lock()
        try:
            with open(self.path, encoding="utf-8") as f:
                self.data = json.load(f)
        except (OSError, ValueError):
            self.data = {}
        self.data.setdefault("sessions", {})

    def _save(self):
        tmp = self.path + ".new"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=1)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    def has_password(self):
        return bool(self.data.get("hash"))

    @staticmethod
    def _hash(pw, salt):
        return hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), ITERATIONS).hex()

    def set_password(self, pw):
        with self.lock:
            salt = secrets.token_hex(16)
            self.data.update(salt=salt, hash=self._hash(pw, salt), sessions={})
            self._save()

    def check(self, pw):
        if not self.has_password():
            return False
        return hmac.compare_digest(self._hash(pw, self.data["salt"]), self.data["hash"])

    def new_session(self):
        token = secrets.token_urlsafe(32)
        with self.lock:
            now = time.time()
            s = {k: v for k, v in self.data["sessions"].items() if v > now}
            s[hashlib.sha256(token.encode()).hexdigest()] = now + SESSION_DAYS * 86400
            self.data["sessions"] = s
            self._save()
        return token

    def valid(self, token):
        if not token:
            return False
        exp = self.data["sessions"].get(hashlib.sha256(token.encode()).hexdigest())
        return bool(exp and exp > time.time())

    def end(self, token):
        with self.lock:
            self.data["sessions"].pop(hashlib.sha256((token or "").encode()).hexdigest(), None)
            self._save()


def home_network(addr):
    """Whether addr is this machine itself or on one of its home networks: the subnets of its own
    home-network interfaces (relay.lan_networks), never a VPN's, nor every private range."""
    from . import relay
    host, _, scope = addr.partition("%")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip.is_loopback:
        return True
    if scope and (scope.startswith(relay.SKIP) or scope.isdigit() and _ifname(int(scope)).startswith(relay.SKIP)):
        return False                    # link-local through a VPN or a bridge
    return any(ip.version == n.version and ip in n for n in relay.lan_networks())


def _ifname(index):
    import socket
    try:
        return socket.if_indextoname(index)
    except OSError:
        return ""


# ---- the page
CSS = """
:root{--bg:#15102a;--panel:#211a3d;--rim:#5fe3ff55;--fg:#e4e0fb;--dim:#9c93c6;--gold:#ffd966;--cyan:#5fe3ff;
--green:#39ff14;--pink:#ff5a7a;--field:#191331}
*{box-sizing:border-box}
body{margin:0;background:radial-gradient(1200px 600px at 20% -10%,#2d2160,transparent),var(--bg);color:var(--fg);
font:16px/1.45 "DejaVu Sans",system-ui,sans-serif;min-height:100vh}
main{max-width:760px;margin:0 auto;padding:28px 18px 60px}
h1{font:700 28px "DejaVu Sans Mono",monospace;color:var(--cyan);margin:0;letter-spacing:.5px}
h1 small{display:block;font:13px "DejaVu Sans",sans-serif;color:var(--dim);letter-spacing:0;margin-top:2px}
h2{font:700 15px "DejaVu Sans Mono",monospace;color:var(--gold);text-transform:uppercase;letter-spacing:1.5px;margin:0 0 12px}
section{background:var(--panel);border:1px solid var(--rim);border-radius:14px;padding:18px 20px;margin-top:18px;
box-shadow:0 8px 30px #0006}
header{display:flex;align-items:flex-end;justify-content:space-between;gap:12px}
.state{display:flex;align-items:center;gap:10px;font-size:18px}
.dot{width:12px;height:12px;border-radius:50%;background:var(--dim);box-shadow:0 0 0 3px #ffffff10}
.dot.wake{background:var(--green);box-shadow:0 0 10px var(--green)}
.dot.command,.dot.thinking,.dot.prompt{background:var(--cyan);box-shadow:0 0 10px var(--cyan)}
.dot.off{background:var(--pink)}
.note{color:var(--dim);font-size:14px;margin:6px 0 0}
.alert{color:var(--pink);font-weight:700}
.err{color:var(--pink)}
ul.items{list-style:none;padding:0;margin:0}
ul.items li{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:8px 0;border-top:1px solid #ffffff12}
ul.items li:first-child{border-top:0}
.k{font:12px "DejaVu Sans Mono",monospace;color:var(--gold);text-transform:uppercase;margin-right:8px}
.heard td{padding:6px 10px 6px 0;vertical-align:top;border-top:1px solid #ffffff12}
.heard td.t{color:var(--dim);font:13px "DejaVu Sans Mono",monospace;white-space:nowrap}
.heard .a{color:var(--cyan)}
form.grid{display:grid;grid-template-columns:170px 1fr;gap:12px 16px;align-items:center}
form.grid label{color:var(--dim)}
input[type=text],input[type=password],select,input[type=number],textarea{width:100%;background:var(--field);color:var(--fg);
border:1px solid #7c6bd6;border-radius:8px;padding:9px 10px;font:inherit}
input:focus,select:focus,textarea:focus{outline:2px solid var(--cyan);outline-offset:1px}
input[type=range]{width:100%;accent-color:var(--cyan)}
.row{display:flex;gap:10px;align-items:center}
button{background:linear-gradient(#3a2d78,#2a2059);color:var(--fg);border:1px solid var(--cyan);border-radius:9px;
padding:9px 16px;font:600 15px "DejaVu Sans",sans-serif;cursor:pointer}
button:hover{background:#43348c}
button.main{background:linear-gradient(#5fe3ff,#33b8d6);color:#10213a;border-color:#9ff0ff}
button.small{padding:5px 11px;font-size:13px;border-color:#ff5a7a99}
.actions{grid-column:1/-1;display:flex;gap:10px;justify-content:flex-end;margin-top:6px}
.saved{color:var(--green);font-weight:600}
.login{max-width:380px;margin:12vh auto}
.login form{display:grid;gap:12px}
@media (max-width:560px){form.grid{grid-template-columns:1fr}.actions{justify-content:stretch}header{display:block}}
"""

SCRIPT = """
async function refresh(){
  try{
    const r=await fetch('api/status',{credentials:'same-origin'}); if(!r.ok) return;
    const s=await r.json();
    document.getElementById('dot').className='dot '+s.state;
    document.getElementById('stateword').textContent=s.state_words;
    document.getElementById('alert').textContent=s.alert||'';
    document.getElementById('err').textContent=s.error||'';
  }catch(e){}
}
setInterval(refresh,2000);
async function findTown(){
  const q=document.getElementById('town').value.trim(); const box=document.getElementById('places');
  if(!q) return; box.textContent='Looking…';
  const r=await fetch('api/places?q='+encodeURIComponent(q),{credentials:'same-origin'});
  const list=await r.json(); box.textContent='';
  if(!list.length){box.textContent='No town found by that name.';return;}
  const sel=document.createElement('select'); sel.name='place_pick';
  list.forEach((p,i)=>{const o=document.createElement('option');o.value=JSON.stringify(p);o.textContent=p.name;sel.appendChild(o);});
  box.appendChild(sel);
}
"""


def _e(s):
    return html.escape(str(s if s is not None else ""), quote=True)


def _page(title, body, script=True):
    return ("<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            "<title>%s</title><style>%s</style></head><body><main>%s</main>%s</body></html>"
            % (_e(title), CSS, body, "<script>%s</script>" % SCRIPT if script else "")).encode()


def _when(ts, now):
    import datetime as dt
    from . import words as W
    try:
        return W.say_time(dt.datetime.fromtimestamp(ts), dt.datetime.fromtimestamp(now))
    except Exception:       # noqa: BLE001
        return time.strftime("%H:%M", time.localtime(ts))


def main_page(app, msg=""):
    s = app.settings
    name = (s.get("name") or "").strip()
    now = time.time()
    ears = app.ears
    state = "off" if s.get("muted") else app.ears_state
    err = getattr(ears, "error", None) or ""
    title = name or APP_NAME

    items = []
    for it in sorted(app.items.of("timer", "remind", "every", "schedule"), key=lambda i: i["due"] or 0):
        kind = {"timer": "Timer", "remind": "Reminder", "every": "Repeats", "schedule": "Schedule"}[it["kind"]]
        if it["kind"] == "schedule" and it.get("rule"):
            what = store.describe_rule(it["rule"])
        else:
            what = it.get("label") or ("Alarm" if it.get("alarm") else "")
        due = (" — %s" % _when(it["due"], now)) if it.get("due") else ""
        items.append("<li><span><span class='k'>%s</span>%s%s</span>"
                     "<form method='post' action='remove'><input type='hidden' name='id' value='%s'>"
                     "<button class='small'>Cancel</button></form></li>" % (_e(kind), _e(what), _e(due), _e(it["id"])))
    items_html = "<ul class='items'>%s</ul>" % "".join(items) if items else "<p class='note'>Nothing set.</p>"

    heard = "".join("<tr><td class='t'>%s</td><td>%s<br><span class='a'>%s</span></td></tr>"
                    % (_e(time.strftime("%H:%M", time.localtime(t))), _e(h), _e(a))
                    for t, h, a in app.heard)
    heard_html = "<table class='heard'>%s</table>" % heard if heard else "<p class='note'>Nothing yet.</p>"

    def options(choices, current, blank=None):
        out = []
        if blank is not None:
            out.append((blank[0], blank[1]))
        out += choices
        if current and current not in [c for c, _ in out]:
            out.append((current, current))
        return "".join("<option value='%s'%s>%s</option>" % (_e(v), " selected" if v == current else "", _e(label))
                       for v, label in out)

    voices = [(v, speech.VOICE_NAMES.get(v, v)) for v in speech.voice_choices()] + [("", "Robot (espeak-ng)")]
    mics = hearing.sources()
    spk = hearing.sinks()
    place = s.get("weather_place") or {}
    body = """
<header><h1>%(title)s<small>%(app)s %(ver)s · on this Kodi box</small></h1>
<form method='post' action='logout'><button class='small'>Sign out</button></form></header>
<section><h2>Now</h2>
<div class='state'><span id='dot' class='dot %(state)s'></span><span id='stateword'>%(stateword)s</span></div>
<p class='note'>%(listening)s</p>
<p id='alert' class='alert'>%(alert)s</p><p id='err' class='err'>%(err)s</p>
</section>
<section><h2>Timers and reminders</h2>%(items)s</section>
<section><h2>Ask it</h2>
<form method='post' action='ask' class='row'><input type='text' name='text' placeholder='What time is it?' autocomplete='off'>
<button class='main'>Ask</button></form>
<p class='note'>Answered aloud, as if it had been said.</p></section>
<section><h2>Heard lately</h2>%(heard)s</section>
<section><h2>Settings</h2>%(msg)s
<form method='post' action='settings' class='grid'>
<label for='name'>Name</label><input type='text' id='name' name='name' value='%(name)s' required>
<label for='voice'>Voice</label><select id='voice' name='voice'>%(voices)s</select>
<label for='volume'>Volume</label><div class='row'><input type='range' id='volume' name='volume' min='0.1' max='1.5' step='0.05' value='%(volume)s'
 oninput="this.nextElementSibling.textContent=Math.round(this.value*100)+'%%'"><span>%(volpct)d%%</span></div>
<label for='mic'>Microphone</label><select id='mic' name='mic'>%(mics)s</select>
<label for='speaker'>Speaker</label><select id='speaker' name='speaker'>%(spk)s</select>
<label for='town'>Town (weather)</label><div><div class='row'><input type='text' id='town' value='%(town)s' placeholder='Town'>
 <button type='button' onclick='findTown()'>Find</button></div><div id='places' class='note'>%(placenote)s</div></div>
<label for='sens'>Wake sensitivity</label><div class='row'><input type='range' id='sens' name='sensitivity' min='0.5' max='0.95' step='0.05' value='%(sens)s'
 oninput="this.nextElementSibling.textContent=this.value"><span>%(sens)s</span></div>
<label for='users'>Who it's for</label><div><textarea id='users' name='users' rows='3'>%(users)s</textarea>
 <div class='note'>One person a line, each name they go by after a comma: Ron, Dad. “Tell Dad …” on any Assistant comes here.</div></div>
<label for='locations'>Locations</label><div><input type='text' id='locations' name='locations' value='%(locations)s' placeholder="Lara's room, Kids' rooms">
 <div class='note'>Where it is, separated by commas: “tell the kids' rooms …” comes here.</div></div>
<label for='snooze'>Snooze (minutes)</label><input type='number' id='snooze' name='snooze_minutes' min='1' max='60' value='%(snooze)s'>
<label for='chime'>Chime on its name</label><div><input type='checkbox' id='chime' name='chime' %(chime)s></div>
<label for='muted'>Mute (stop listening)</label><div><input type='checkbox' id='muted' name='muted' %(muted)s></div>
<div class='actions'><button type='submit' name='test' value='1'>Save and test the voice</button><button class='main'>Save</button></div>
</form></section>
<section><h2>Password</h2>
<form method='post' action='password' class='grid'>
<label for='old'>Current password</label><input type='password' id='old' name='old' autocomplete='current-password' required>
<label for='new'>New password</label><input type='password' id='new' name='new' minlength='6' autocomplete='new-password' required>
<div class='actions'><button>Change password</button></div></form></section>
""" % dict(
        title=_e(title), app=_e(APP_NAME), ver=_e(VERSION), state=_e(state), stateword=_e(STATE_WORDS.get(state, state)),
        listening=_e("Say “%s” and then your request." % name) if name else "Give it a name below to start listening.",
        alert=_e(app.alert_text), err=_e(err), items=items_html, heard=heard_html, msg=msg,
        name=_e(name), voices=options(voices, s.get("voice") or ""), volume=_e(s.get("volume", store.DEFAULT_VOLUME)),
        volpct=round(100 * float(s.get("volume", store.DEFAULT_VOLUME))),
        mics=options(mics, s.get("mic") or "", blank=("", "Default")), spk=options(spk, s.get("speaker") or "", blank=("", "Default")),
        town=_e(place.get("short") or place.get("name") or ""),
        placenote=_e("Weather for %s." % place.get("name")) if place.get("name") else "No town set: weather asks for one.",
        sens=_e(s.get("sensitivity", 0.75)), snooze=_e(s.get("snooze_minutes", 9)),
        users=_e(users.to_text(users.load()).replace(",", ", ")), locations=_e(", ".join(users.places(s))),
        chime="checked" if s.get("chime", True) else "", muted="checked" if s.get("muted") else "")
    return _page(title, body)


def login_page(first, msg=""):
    if first:
        inner = """<h1>Set a password</h1><p class='note'>This Assistant has no password yet. Choose one: it's asked for
whenever its settings are opened from this network.</p>%s
<form method='post' action='setup'><input type='password' name='new' placeholder='New password' minlength='6' autocomplete='new-password' required autofocus>
<input type='password' name='again' placeholder='Again' minlength='6' autocomplete='new-password' required>
<button class='main'>Set password</button></form>""" % msg
    else:
        inner = """<h1>Sign in</h1><p class='note'>The Assistant's settings on this Kodi box.</p>%s
<form method='post' action='login'><input type='password' name='password' placeholder='Password' autocomplete='current-password' required autofocus>
<button class='main'>Sign in</button></form>""" % msg
    return _page(APP_NAME, "<section class='login'>%s</section>" % inner, script=False)


# ---- the server
class Handler(BaseHTTPRequestHandler):
    server_version = "BPSSAssistant"
    sys_version = ""
    timeout = READ_TIMEOUT

    def log_message(self, fmt, *a):
        log("web:", self.client_address[0], fmt % a)

    @property
    def app(self):
        return self.server.app

    @property
    def auth(self):
        return self.server.auth

    def _token(self):
        c = cookies.SimpleCookie(self.headers.get("Cookie") or "")
        return c[COOKIE].value if COOKIE in c else None

    def _send(self, code, body=b"", ctype="text/html; charset=utf-8", headers=()):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _redirect(self, where="./", headers=()):
        self._send(303, b"", headers=(("Location", where),) + tuple(headers))

    def _cookie(self, token, max_age):
        return ("Set-Cookie", "%s=%s; Path=/; Max-Age=%d; HttpOnly; SameSite=Strict" % (COOKIE, token, max_age))

    def _allowed(self):
        if not home_network(self.client_address[0]):
            self._send(403, b"Only the home network may use this page.", "text/plain")
            return False
        return True

    def _form(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return None
        if n < 0:
            return None
        raw = self.rfile.read(min(n, 65536)).decode("utf-8", errors="replace")
        return {k: v[-1] for k, v in urllib.parse.parse_qs(raw, keep_blank_values=True).items()}

    def _same_origin(self):
        """A form must come from this page itself (with SameSite cookies, a second lock)."""
        origin = self.headers.get("Origin")
        if not origin or origin == "null":
            return True
        return urllib.parse.urlsplit(origin).netloc == (self.headers.get("Host") or "")

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self._allowed():
            return
        path = urllib.parse.urlsplit(self.path).path
        if path == "/api/hello":                # other Assistants finding this one (relay.py)
            name = (self.app.settings.get("name") or "").strip()
            return self._send(200, json.dumps({"assistant": APP_NAME, "name": name, "version": VERSION,
                                               "users": users.names(), "places": users.places(self.app.settings)}).encode(),
                              "application/json")
        if self.server.api_only:
            return self._send(404, b"Not found", "text/plain")
        signed = self.auth.valid(self._token())
        if not signed:
            if path.startswith("/api/"):
                return self._send(401, b"{}", "application/json")
            return self._send(200, login_page(not self.auth.has_password()))
        if path == "/":
            return self._send(200, main_page(self.app))
        if path == "/api/status":
            a = self.app
            state = "off" if a.settings.get("muted") else a.ears_state
            return self._send(200, json.dumps({"state": state, "state_words": STATE_WORDS.get(state, state),
                                               "alert": a.alert_text, "error": getattr(a.ears, "error", None) or ""}).encode(),
                              "application/json")
        if path == "/api/places":
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("q", [""])[0].strip()
            try:
                found = weather.find_places(q) if q else []
            except Exception as e:      # noqa: BLE001
                log("web: town search failed:", e)
                found = []
            return self._send(200, json.dumps(found).encode(), "application/json")
        self._send(404, b"Not found", "text/plain")

    def do_POST(self):
        if not self._allowed():
            return
        path = urllib.parse.urlsplit(self.path).path
        if path == "/api/message":              # from another Assistant on the home network (relay.py)
            return self._message()
        if self.server.api_only:
            return self._send(404, b"Not found", "text/plain")
        if not self._same_origin():
            return self._send(403, b"Forms only from this page.", "text/plain")
        f = self._form()
        if f is None:
            self.close_connection = True
            return self._send(400, b"Bad Content-Length.", "text/plain")
        if path == "/setup" and not self.auth.has_password():
            if len(f.get("new", "")) < 6 or f.get("new") != f.get("again"):
                return self._send(200, login_page(True, "<p class='err'>The two passwords must match and have at least 6 characters.</p>"))
            self.auth.set_password(f["new"])
            log("web: password set from", self.client_address[0])
            return self._redirect(headers=(self._cookie(self.auth.new_session(), SESSION_DAYS * 86400),))
        if path == "/login":
            if self.auth.check(f.get("password", "")):
                return self._redirect(headers=(self._cookie(self.auth.new_session(), SESSION_DAYS * 86400),))
            time.sleep(1.0)                     # a guess costs a second
            log("web: wrong password from", self.client_address[0])
            return self._send(200, login_page(False, "<p class='err'>That password isn't right.</p>"))
        token = self._token()
        if not self.auth.valid(token):
            return self._redirect()
        a = self.app
        if path == "/logout":
            self.auth.end(token)
            return self._redirect(headers=(self._cookie("", 0),))
        if path == "/remove":
            a.items.remove([f.get("id", "")])
            return self._redirect()
        if path == "/ask":
            text = f.get("text", "").strip()
            if text:
                threading.Thread(target=a.answer, args=(text, False), daemon=True).start()
                time.sleep(1.5)                 # most answers are ready by then: the page shows it
            return self._redirect()
        if path == "/password":
            if not self.auth.check(f.get("old", "")):
                time.sleep(1.0)
                return self._send(200, main_page(a, "<p class='err'>The current password isn't right.</p>"))
            if len(f.get("new", "")) < 6:
                return self._send(200, main_page(a, "<p class='err'>A password needs at least 6 characters.</p>"))
            self.auth.set_password(f["new"])
            return self._redirect(headers=(self._cookie(self.auth.new_session(), SESSION_DAYS * 86400),))
        if path == "/settings":
            return self._send(200, main_page(a, self._save_settings(f)))
        self._send(404, b"Not found", "text/plain")

    def _message(self):
        if not self.server.receiving.acquire(blocking=False):
            self.close_connection = True
            return self._send(503, b'{"busy": true}', "application/json")
        try:
            return self._take_message()
        finally:
            self.server.receiving.release()

    def _take_message(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0 or n > MAX_MESSAGE:
            self.close_connection = True
            return self._send(413, b"{}", "application/json")
        from .held import Held, wipe_bytes
        body = bytearray(n)                     # read straight into the buffer that gets wiped
        got = 0
        view = memoryview(body)
        end = time.monotonic() + MESSAGE_SECONDS
        try:
            while got < n and time.monotonic() < end:
                k = self.rfile.readinto1(view[got:])     # one read at a time, so the clock is seen
                if not k:
                    break
                got += k
        except OSError:                         # silent too long (READ_TIMEOUT), or gone
            pass
        finally:
            view.release()
        if got < n:
            wipe_bytes(body)
            self.close_connection = True
            log("web: message from", self.client_address[0], "cut off after %d of %d bytes" % (got, n))
            return self._send(408, b"{}", "application/json")
        sender = urllib.parse.unquote(self.headers.get("X-From") or "")[:40]
        text = urllib.parse.unquote(self.headers.get("X-Text") or "")[:500]
        to = " ".join(urllib.parse.unquote(self.headers.get("X-To") or "").split())[:40]

        def listed(h):
            try:
                v = json.loads(urllib.parse.unquote(self.headers.get(h) or "null"))
            except ValueError:
                return None
            return v if isinstance(v, list) else None
        wav = None
        if body[:4] == b"RIFF" and body[8:12] == b"WAVE":
            wav = Held(body, "the message from %s" % (sender or "another assistant"))
        else:
            wipe_bytes(body)
        if not wav and not text.strip():
            return self._send(400, b"{}", "application/json")
        if sender:                              # the sender is on the network too: remember where
            from . import relay
            host = self.client_address[0]
            if host.startswith("::ffff:"):
                host = host[7:]
            try:
                port = int(self.headers.get("X-Port") or relay.PORT)
                if not 1 <= port <= 65535:
                    port = relay.PORT
            except ValueError:
                port = relay.PORT
            relay.remember(sender, host, port, listed("X-Users"), listed("X-Places"))
        if self.app.receive(sender, text, wav, to) is False:
            return self._send(503, b'{"busy": true}', "application/json")     # its speaker is taken
        return self._send(200, b'{"ok": true}', "application/json")

    def _save_settings(self, f):
        """A field the form didn't send keeps its setting: a page left open since before an update
        lacks the newer fields. One sent empty was cleared. (An unticked box is never sent, so
        chime and muted, on every version's page, are off when missing.)"""
        s = self.app.settings
        name = " ".join(f.get("name", "").split())[:40]
        if not name:
            return "<p class='err'>It needs a name to listen for.</p>"
        if name.lower() != (s.get("name") or "").lower():
            s["heard_as"] = []

        def num(key, lo, hi, default):
            try:
                return min(hi, max(lo, float(f[key].strip().replace(",", "."))))
            except (KeyError, ValueError):
                return s.get(key, default)
        s.update(name=name, volume=round(num("volume", 0.1, 1.5, store.DEFAULT_VOLUME), 2),
                 sensitivity=round(num("sensitivity", 0.5, 0.95, 0.75), 2),
                 snooze_minutes=int(num("snooze_minutes", 1, 60, 9)),
                 chime="chime" in f, muted="muted" in f)
        s.update({k: f[k] for k in ("voice", "mic", "speaker") if k in f})
        if "locations" in f:
            s["locations"] = users.parse_places(f["locations"])
        if "users" in f:
            users.save(users.parse(f["users"]))
        if f.get("place_pick"):
            try:
                p = json.loads(f["place_pick"])
                if isinstance(p, dict) and {"name", "lat", "lon"} <= set(p):
                    s["weather_place"] = p
            except ValueError:
                pass
        s.save()
        self.app.settings_changed()
        log("web: settings saved from", self.client_address[0])
        if f.get("test"):
            self.app.say_test("Hello, I'm %s." % name)
        return "<p class='saved'>Saved.</p>"


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    address_family = __import__("socket").AF_INET6

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.receiving = threading.BoundedSemaphore(MAX_RECEIVING)     # uploads of messages under way

    def server_bind(self):
        import socket
        try:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)     # IPv4 too
        except OSError:
            pass
        super().server_bind()


def serve(app, port=None, api_only=False):
    """Listens on 8765, or the first free fallback (relay.PORTS); port (or BPSS_ASSISTANT_WEB_PORT)
    picks one alone. api_only: only /api/hello and /api/message (a desktop Assistant). None when
    no port could be had: the Assistant still sends messages, it just can't be found."""
    from . import relay
    srv = None
    for p in ([port or PORT] if (port or PORT) else relay.PORTS):
        try:
            srv = Server(("::", p), Handler)
            break
        except OSError as e:
            log("web: port %d not free (%s)" % (p, e.strerror or e))
    if srv is None:
        log("web: no port free: other Assistants can't find this one")
        return None
    srv.app, srv.api_only = app, api_only
    srv.auth = None if api_only else Auth()
    relay.MY_PORT = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True, name="web").start()
    log("%s on port %d" % ("messages" if api_only else "settings page", srv.server_address[1]))
    return srv
