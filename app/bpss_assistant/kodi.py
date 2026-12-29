"""Music through Kodi, for the Assistant on a Kodi box (headless.py). Songs are found the same way as
on the desktop (yt-dlp reading YouTube Music's song search, no download) and played by Kodi through
the box's YouTube add-on (plugin.video.ytlite), so they come out of the same speaker as everything
Kodi plays. Kodi is driven over its JSON-RPC port (9090, this machine only).

When the Assistant hears its name, whatever Kodi is playing pauses (a song or a film alike) and
goes on after the answer, as the music frame does on the desktop."""
import json
import os
import random
import re
import socket
import threading
import time

from . import music

HOST = os.environ.get("BPSS_ASSISTANT_KODI_HOST") or "127.0.0.1"
PORT = int(os.environ.get("BPSS_ASSISTANT_KODI_PORT") or 9090)
PLUGIN = "plugin://plugin.video.ytlite/?mode=play&id=%s"
VIDEO_PLAYLIST = 1


def _log(*a):
    from .hearing import log
    log("kodi:", *a)


class Kodi:
    """A JSON-RPC client: one request at a time, a fresh connection each time (Kodi may restart)."""

    def __init__(self, host=HOST, port=PORT, timeout=5.0):
        self.host, self.port, self.timeout = host, port, timeout
        self.lock = threading.Lock()
        self.n = 0

    def call(self, method, params=None):
        """The result, or None when Kodi isn't there or says no."""
        with self.lock:
            self.n += 1
            req = {"jsonrpc": "2.0", "id": self.n, "method": method}
            if params is not None:
                req["params"] = params
            try:
                with socket.create_connection((self.host, self.port), timeout=self.timeout) as s:
                    s.sendall(json.dumps(req).encode())
                    reply = self._read_reply(s, self.n)
            except (OSError, ValueError) as e:
                _log(method, "failed:", e)
                return None
        if reply is None or "error" in reply:
            _log(method, "error:", reply and reply.get("error"))
            return None
        return reply.get("result")

    def _read_reply(self, s, want_id):
        """Kodi sends whole JSON objects one after another (notifications too), with nothing between
        them: read until the reply with our id is complete."""
        dec = json.JSONDecoder()
        buf = ""
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk.decode("utf-8", errors="replace")
            while buf:
                buf = buf.lstrip()
                try:
                    obj, end = dec.raw_decode(buf)
                except ValueError:
                    break           # not complete yet
                buf = buf[end:]
                if isinstance(obj, dict) and obj.get("id") == want_id:
                    return obj
        return None

    # ---- the player
    def active(self):
        """The id of the active audio or video player, or None."""
        for p in self.call("Player.GetActivePlayers") or []:
            if p.get("type") in ("audio", "video"):
                return p.get("playerid")
        return None

    def speed(self, pid):
        r = self.call("Player.GetProperties", {"playerid": pid, "properties": ["speed"]})
        return None if r is None else r.get("speed")

    def item(self, pid):
        r = self.call("Player.GetItem", {"playerid": pid, "properties": ["title", "artist", "studio", "file"]})
        return (r or {}).get("item") or {}


def _artist(item):
    """Who it's by, from what the add-on tells Kodi: the artist, else the channel ('X - Topic' → X)."""
    names = item.get("artist") or item.get("studio") or []
    name = names[0] if names else ""
    return re.sub(r"\s*-\s*Topic$", "", name).strip()


class KodiMusic:
    """music.BACKEND for a Kodi box."""

    def __init__(self, kodi=None):
        self.k = kodi or Kodi()

    def _open(self, vids):
        """Play these songs in order, in Kodi's video playlist (the add-on's items are videos)."""
        k = self.k
        if k.call("Playlist.Clear", {"playlistid": VIDEO_PLAYLIST}) is None:
            return False
        items = [{"file": PLUGIN % v} for v in vids]
        if k.call("Playlist.Add", {"playlistid": VIDEO_PLAYLIST, "item": items}) is None:
            return False
        return k.call("Player.Open", {"item": {"playlistid": VIDEO_PLAYLIST, "position": 0}}) is not None

    def _playing(self, vid, secs=15.0):
        """What Kodi is playing once it's this song (the add-on takes a few seconds to find the
        stream), or None after secs."""
        t0 = time.monotonic()
        while time.monotonic() - t0 < secs:
            pid = self.k.active()
            if pid is not None:
                it = self.k.item(pid)
                if vid in (it.get("file") or "") or (it.get("title") and self.k.speed(pid)):
                    return it
            time.sleep(0.5)
        return None

    def play(self, query):
        hit = music.find(query)
        if not hit:
            return "I couldn't find %s on YouTube Music." % query
        vid, title = hit
        if not self._open([vid]):
            return "Kodi isn't answering, so I can't play that."
        it = self._playing(vid)
        by = _artist(it or {})
        song = music._short((it or {}).get("title") or title)
        return music._say("Playing %s by %s" % (song, by) if by else "Playing %s" % song)

    def shuffle(self, artist, heard=None):
        name = artist
        if heard:
            m = re.search(r"\b%s\b" % r"\W+".join(map(re.escape, artist.split())), heard, re.I)
            if m:
                name = m.group(0)
        vids = music.find_songs(artist, 20)
        if not vids:
            return "I couldn't find %s on YouTube Music." % name
        random.shuffle(vids)
        if not self._open([v for v, _t in vids]):
            return "Kodi isn't answering, so I can't play that."
        it = self._playing(vids[0][0])
        song = music._short((it or {}).get("title") or vids[0][1])
        by = _artist(it or {})
        return music._say("Shuffling %s. First up, %s%s" % (name, song, " by %s" % by if by else ""))

    def shuffle_current(self):
        """Shuffle more music by whoever Kodi is playing right now."""
        pid = self.k.active()
        if pid is None:
            return "Nothing is playing right now."
        by = _artist(self.k.item(pid))
        if not by:
            return "I don't know who's playing right now."
        return self.shuffle(by, by)

    def control(self, action):
        pid = self.k.active()
        if pid is None:
            return False
        if action == "pause":
            return self.k.call("Player.PlayPause", {"playerid": pid, "play": False}) is not None
        if action == "resume":
            return self.k.call("Player.PlayPause", {"playerid": pid, "play": True}) is not None
        if action in ("next", "previous"):
            return self.k.call("Player.GoTo", {"playerid": pid, "to": action}) is not None
        if action == "stop":
            return self.k.call("Player.Stop", {"playerid": pid}) is not None
        return False

    def pause_if_playing(self, confirm=2.0):
        """Pause whatever Kodi is playing and wait (up to confirm seconds) until Kodi says it has
        stopped. True when something was playing."""
        pid = self.k.active()
        if pid is None or not self.k.speed(pid):
            return False
        t0 = time.monotonic()
        while time.monotonic() - t0 < confirm:
            self.k.call("Player.PlayPause", {"playerid": pid, "play": False})
            if self.k.speed(pid) == 0:
                return True
            time.sleep(0.1)
        return True

    def resume(self, _paused=True):
        pid = self.k.active()
        if pid is not None:
            self.k.call("Player.PlayPause", {"playerid": pid, "play": True})
