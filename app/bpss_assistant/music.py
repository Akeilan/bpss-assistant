"""Songs on YouTube Music, played in BPSS Assistant's own music frame (player.py): every song in the
same frame, and play / pause / next / back act on it.

The top match is found with yt-dlp reading YouTube Music's own song search (no download); the frame
opens music.youtube.com/watch?v=<id>. If yt-dlp is missing or YouTube has changed under it, the frame
shows the search instead. PLAYER is set by the app; these functions may be called from any thread."""
import shutil
import subprocess
import urllib.parse

from . import player as P

SEARCH = "https://music.youtube.com/search?q=%s"
PLAYER = None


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


def play(query):
    """Play the song; returns what to say."""
    if PLAYER is None:
        return "The music frame isn't available."
    hit = find(query)
    if hit:
        vid, title = hit
        P.call(PLAYER.play_id, vid)
        return "Playing %s." % title.split(" (")[0]
    P.call(PLAYER.search, query)
    return "I couldn't pick the song for you, so here's YouTube Music's search for %s." % query


def control(action):
    """pause / resume / next / previous in the music frame. True when it took it."""
    return bool(PLAYER is not None and P.call(PLAYER.control, action))


def pause_if_playing():
    """Pause the music while the assistant listens. True when it paused it."""
    if PLAYER is not None and P.call(PLAYER.playing):
        return bool(P.call(PLAYER.control, "pause"))
    return False


def resume(_paused=True):
    if PLAYER is not None:
        P.call(PLAYER.control, "resume")
