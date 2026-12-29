"""kodi.py against a stand-in Kodi (a JSON-RPC server on a local port): replies split across
packets and mixed with Kodi's notifications are read right; play, pause and resume send the right
calls; a missing Kodi gives a plain answer, not a crash. No real Kodi, no network.
Run: python3 tests/test_kodi.py"""
import json
import os
import socket
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from bpss_assistant import kodi, music  # noqa: E402

calls = []
state = {"speed": 1, "item": {"title": "Fifth of May", "studio": ["Zach Bryan - Topic"], "file": "plugin://x/?id=c8980YK8D74"}}


def answer(req):
    m, p = req["method"], req.get("params") or {}
    calls.append((m, p))
    if m == "Player.GetActivePlayers":
        return [{"playerid": 1, "type": "video"}]
    if m == "Player.GetProperties":
        return {"speed": state["speed"]}
    if m == "Player.GetItem":
        return {"item": state["item"]}
    if m == "Player.PlayPause":
        state["speed"] = 1 if p.get("play") else 0
        return {"speed": state["speed"]}
    return "OK"


def serve(sock):
    while True:
        c, _ = sock.accept()
        with c:
            req = json.loads(c.recv(65536).decode())
            note = json.dumps({"jsonrpc": "2.0", "method": "Player.OnPause", "params": {"data": {}}})
            reply = json.dumps({"jsonrpc": "2.0", "id": req["id"], "result": answer(req)})
            data = (note + reply).encode()
            c.sendall(data[:7]); time.sleep(0.02); c.sendall(data[7:])     # split, after a notification


srv = socket.socket()
srv.bind(("127.0.0.1", 0))
srv.listen()
threading.Thread(target=serve, args=(srv,), daemon=True).start()
port = srv.getsockname()[1]

fails = 0


def check(what, ok, got=""):
    global fails
    fails += not ok
    print("%s  %s %s" % ("ok  " if ok else "FAIL", what, got))


km = kodi.KodiMusic(kodi.Kodi(port=port))
music.find = lambda q: ("c8980YK8D74", "Fifth of May")
reply = km.play("fifth of may")
check("play names song and artist", reply == "Playing Fifth of May by Zach Bryan.", repr(reply))
check("play queued the add-on item", any(m == "Playlist.Add" and "c8980YK8D74" in json.dumps(p) for m, p in calls))
calls.clear()
check("pause while playing", km.pause_if_playing() is True)
check("paused for real", state["speed"] == 0)
check("nothing to pause when paused", km.pause_if_playing() is False)
km.resume()
check("resumed", state["speed"] == 1)
check("next", km.control("next") and calls[-1] == ("Player.GoTo", {"playerid": 1, "to": "next"}))
gone = kodi.KodiMusic(kodi.Kodi(port=1, timeout=0.5))
check("no Kodi: plain answer", gone.play("x") == "Kodi isn't answering, so I can't play that.", repr(gone.play("x")))
check("no Kodi: nothing to pause", gone.pause_if_playing() is False)
check("artist from a Topic channel", kodi._artist({"studio": ["Bob Marley & The Wailers - Topic"]}) == "Bob Marley & The Wailers")
music.find_songs = lambda q, n=20: [("c8980YK8D74", "Fifth of May")]
sc = km.shuffle_current()
check("shuffle_current uses active Kodi artist", sc.startswith("Shuffling Zach Bryan."), repr(sc))
print("%d failed" % fails)
sys.exit(1 if fails else 0)
