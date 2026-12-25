"""Clean jokes and riddles from free, no-key internet sources with offline fallbacks."""
import json
import random
import re
import urllib.request

_UA = "BPSS-Assistant/0.4"
_TIMEOUT = 4
_STOP = {"a", "an", "the", "is", "it", "its", "to", "of", "in", "on", "for", "i", "think", "my", "guess", "maybe", "answer", "ready", "whats", "what"}

_FALLBACK_JOKES = [
    "Why did the scarecrow win an award? Because he was outstanding in his field.",
    "Why don't scientists trust atoms? Because they make up everything.",
    "What do you call a fake noodle? An impasta.",
    "Why did the bicycle fall over? Because it was two-tired.",
    "What do you call a bear with no teeth? A gummy bear.",
]

_FALLBACK_RIDDLES = [
    ("What has hands, but cannot clap?", "A clock."),
    ("What has to be broken before you can use it?", "An egg."),
    ("What gets wetter the more it dries?", "A towel."),
    ("What has keys that open no locks?", "A piano."),
    ("I speak without a mouth and hear without ears. What am I?", "An echo."),
]


def _get_json(url, headers=None):
    hdrs = {"User-Agent": _UA, "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=_TIMEOUT) as r:
        return json.loads(r.read(65536).decode("utf-8", "replace"))


def _clean_text(s):
    return " ".join((s or "").replace("\r", " ").replace("\n", " ").split()).strip()


def joke():
    """Return one clean joke as a spoken string."""
    # 1. icanhazdadjoke.com: clean, wholesome one-liners
    try:
        d = _get_json("https://icanhazdadjoke.com/")
        j = _clean_text(d.get("joke"))
        if j and len(j) < 400:
            return j
    except Exception:
        pass
    # 2. JokeAPI safe-mode with strict blacklist
    try:
        url = ("https://v2.jokeapi.dev/joke/Any"
               "?blacklistFlags=nsfw,religious,political,racist,sexist,explicit&safe-mode")
        d = _get_json(url)
        if not d.get("error"):
            if d.get("type") == "single":
                j = _clean_text(d.get("joke"))
                if j and len(j) < 400:
                    return j
            elif d.get("type") == "twopart":
                s = _clean_text(d.get("setup"))
                p = _clean_text(d.get("delivery"))
                if s and p and len(s) + len(p) < 400:
                    return f"{s} ... {p}"
    except Exception:
        pass
    return random.choice(_FALLBACK_JOKES)


def check_guess(heard, answer):
    """Return True if the user's spoken sentence contains the key word(s) of the answer."""
    def words(s):
        return {w for w in re.findall(r"[a-z0-9]+", (s or "").lower()) if w not in _STOP and len(w) >= 2}
    key = words(answer)
    if not key:
        return False
    return bool(key & words(heard))


def riddle():
    """Return (question, answer) for a clean, concise riddle."""
    try:
        d = _get_json("https://riddles-api.vercel.app/random")
        q = _clean_text(d.get("riddle"))
        a = _clean_text(d.get("answer"))
        if q and a and len(q) < 220 and len(a) < 120:
            return q, a
    except Exception:
        pass
    return random.choice(_FALLBACK_RIDDLES)
