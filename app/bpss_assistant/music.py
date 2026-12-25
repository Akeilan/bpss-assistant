"""Songs on YouTube Music, played in BPSS Assistant's own music frame (player.py): every song in the
same frame, and play / pause / next / back act on it. Without a screen (headless.py, on a Kodi box)
BACKEND is set instead, and every call goes to it (kodi.py): the same answers, through Kodi.

The top match is found with yt-dlp reading YouTube Music's own song search (no download); the frame
opens music.youtube.com/watch?v=<id>. If yt-dlp is missing or YouTube has changed under it, the frame
shows the search instead. PLAYER is set by the app; these functions may be called from any thread."""
import shutil
import subprocess
import threading
import time
import urllib.parse

SEARCH = "https://music.youtube.com/search?q=%s"
PLAYER = None
BACKEND = None          # an object with play, shuffle, control, pause_if_playing and resume


class _Frame:
    """player.py, imported only when there is a music frame (it needs GTK and WebKit)."""
    def __getattr__(self, name):
        from . import player
        return getattr(player, name)


P = _Frame()


def find(query, timeout=20):
    """(video id, title) of the top song for the query, or None."""
    exe = shutil.which("yt-dlp")
    if not exe:
        return None
    url = SEARCH % urllib.parse.quote_plus(query) + "#songs"
    try:
        r = subprocess.run([exe, "--flat-playlist", "--playlist-items", "1", "--no-warnings", "--ignore-config",
                            "--print", "%(id)s\t%(title)s", url], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    line = (r.stdout or "").strip().splitlines()
    if r.returncode != 0 or not line or "\t" not in line[0]:
        return None
    vid, title = line[0].split("\t", 1)
    return (vid, title) if len(vid) == 11 else None


def find_songs(query, n=20, timeout=30):
    """[(video id, title)] of up to n songs for the query (an artist's name gives their songs)."""
    exe = shutil.which("yt-dlp")
    if not exe:
        return []
    url = SEARCH % urllib.parse.quote_plus(query) + "#songs"
    try:
        r = subprocess.run([exe, "--flat-playlist", "--playlist-items", "1:%d" % n, "--no-warnings", "--ignore-config",
                            "--print", "%(id)s\t%(title)s", url], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return []
    out = []
    for line in (r.stdout or "").splitlines():
        vid, _, title = line.partition("\t")
        if len(vid) == 11 and vid not in [v for v, _t in out]:
            out.append((vid, title))
    return out


def find_artist(query, timeout=20):
    """The YouTube Music artist id (UC…) for a name, or None."""
    exe = shutil.which("yt-dlp")
    if not exe:
        return None
    url = SEARCH % urllib.parse.quote_plus(query) + "#artists"
    try:
        r = subprocess.run([exe, "--flat-playlist", "--playlist-items", "1", "--no-warnings", "--ignore-config",
                            "--print", "%(id)s", url], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    line = (r.stdout or "").strip().splitlines()
    cid = line[0].strip() if line else ""
    return cid if r.returncode == 0 and cid.startswith("UC") and len(cid) == 24 else None


def _short(title):
    """'Redemption Song (Remastered)' -> 'Redemption Song'; a closing '?' or '!' stays, and the reply
    adds no full stop after it."""
    return (title or "").split(" (")[0].strip()


def _say(text):
    text = text.strip()
    return text if text[-1:] in ".?!" else text + "."


def _wait_for(test, secs=8.0):
    """The frame's status once test(status) holds (it's polled every 1.5 s), or None after secs."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < secs:
        st = P.call(PLAYER.now) or {}
        if test(st):
            return st
        time.sleep(0.4)
    return None


def play(query):
    """Play the song; returns what to say: 'Playing <title> by <artist>.' once the frame says what it
    is playing (so a wrong match is heard at once), or just the title if it doesn't say in time."""
    if BACKEND is not None:
        return BACKEND.play(query)
    if PLAYER is None:
        return "The music frame isn't available."
    hit = find(query)
    if hit:
        vid, title = hit
        P.call(PLAYER.play_id, vid)
        st = _wait_for(lambda s: s.get("vid") == vid and s.get("by"))
        if st:
            return _say("Playing %s by %s" % (_short(st.get("song") or title), st["by"]))
        return _say("Playing %s" % _short(title))
    P.call(PLAYER.search, query)
    return "I couldn't pick the song for you, so here's YouTube Music's search for %s." % query


def shuffle_current():
    """Shuffle more music by whoever is currently playing in the music frame."""
    if BACKEND is not None and hasattr(BACKEND, "shuffle_current"):
        return BACKEND.shuffle_current()
    if PLAYER is None:
        return "The music frame isn't available."
    st = P.call(PLAYER.now) or {}
    by = (st.get("by") or "").strip()
    if not by:
        return "I don't know who's playing right now."
    return shuffle(by, by)


def shuffle(artist, heard=None):
    """The artist's own shuffle on YouTube Music (their page's Shuffle button), in the music frame;
    returns what to say, with the first song."""
    if BACKEND is not None:
        return BACKEND.shuffle(artist, heard)
    if PLAYER is None:
        return "The music frame isn't available."
    name = artist
    if heard:                                   # the name as Whisper wrote it, capitals and all
        import re
        m = re.search(r"\b%s\b" % r"\W+".join(map(re.escape, artist.split())), heard, re.I)
        if m:
            name = m.group(0)
    old_vid = (P.call(PLAYER.now) or {}).get("vid")
    cid = find_artist(artist)
    if not cid:
        return "I couldn't find %s on YouTube Music." % name
    P.call(PLAYER.shuffle_artist, cid)
    st = _wait_for(
        lambda s: s.get("song") and s.get("by") and (
            s.get("list", "").startswith("RD") or (old_vid and s.get("vid") and s.get("vid") != old_vid)
        ),
        10.0,
    )
    if st:
        return _say("Shuffling %s. First up, %s by %s" % (name, _short(st["song"]), st["by"]))
    return "Shuffling %s." % name


def control(action):
    """pause / resume / next / previous in the music frame. True when it took it; for next and
    previous, "stuck" when the frame had a song but wouldn't move off it."""
    if BACKEND is not None:
        return BACKEND.control(action)
    if PLAYER is None:
        return False
    if action in ("next", "previous"):
        return _skip(action)
    return bool(P.call(PLAYER.control, action))


# s for the frame to show a new song after each press. YouTube Music's Previous restarts the song
# when it's a few seconds in and only goes back a song from its start, so a first Previous that just
# restarted it is waited for briefly, then pressed again.
SKIP_WAITS = {"next": (3.0, 3.0), "previous": (1.5, 3.0)}


def _log(*a):
    from .hearing import log
    log(*a)


def _skip(action):
    """Next / previous, checked: the frame's song must change (pressed again if it didn't), then the
    song plays at once, since the music was paused while Jeeves listened. A press the page took
    without moving on used to leave the song paused, with nothing said; Previous used to restart
    the song instead of going back."""
    old = (P.call(PLAYER.now) or {}).get("vid")
    if not old:
        return False
    for n, wait in enumerate(SKIP_WAITS[action], 1):
        if not P.call(PLAYER.control, action):
            return False
        st = _wait_for(lambda s: s.get("vid") and s.get("vid") != old, wait)
        if st:
            _log("%s: %s -> %s after press %d" % (action, old, st.get("vid"), n))
            if not st.get("playing"):
                P.call(PLAYER.control, "resume")
            _keep_playing()
            return True
        _log("%s: still on %s after press %d" % (action, old, n))
    P.call(PLAYER.control, "resume")        # couldn't move: the song goes on, rather than staying paused
    return "stuck"


def _keep_playing(secs=3.0):
    """After next / previous: the song plays (pressed again if the page left it paused)."""
    if _wait_for(lambda s: s.get("playing"), secs):
        return
    _log("music: not playing after the skip; pressing play")
    P.call(PLAYER.control, "resume")


def _video_paused(timeout=1.0):
    """Asks the page itself whether its player has stopped: True, False, or None (no answer)."""
    box, ev = [None], threading.Event()
    P.call(PLAYER._js, "(() => { const v = document.querySelector('video'); return v ? String(v.paused) : 'none'; })()",
           lambda out: (box.__setitem__(0, out), ev.set()))
    if not ev.wait(timeout):
        return None
    return box[0] in ("true", "none")


def pause_if_playing(confirm=2.0):
    """Pause the music while the assistant listens, and wait (up to confirm seconds) until the page
    says it has really stopped. True when the music was playing."""
    if BACKEND is not None:
        return BACKEND.pause_if_playing(confirm)
    if PLAYER is None or not P.call(PLAYER.playing):
        return False
    P.call(PLAYER.control, "pause")
    t0 = time.monotonic()
    while time.monotonic() - t0 < confirm:
        if _video_paused():
            return True
        P.call(PLAYER.control, "pause")
        time.sleep(0.1)
    return True


def resume(_paused=True):
    if BACKEND is not None:
        return BACKEND.resume(_paused)
    if PLAYER is not None:
        P.call(PLAYER.control, "resume")
