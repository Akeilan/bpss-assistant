"""What a spoken request means. parse(text, now) -> a dict with 'kind' and what that kind needs.
Pure: the request as Whisper wrote it in, the time now; nothing is set or said here.

Kinds: timer, timer_cancel, timer_left, remind (at a time), remind_every (at intervals), schedule
(repeating on days, or monthly), reminder_cancel, list, play, music (pause / resume / next /
previous), shuffle (an artist), stop, snooze, time, date, weather, spell, math, units, money, unknown."""
import re

from . import calc
from . import words as W

DAYSET = {"weekday": [0, 1, 2, 3, 4], "weekdays": [0, 1, 2, 3, 4], "weekend": [5, 6], "weekends": [5, 6],
          "day": list(range(7)), "night": list(range(7)), "morning": list(range(7)), "evening": list(range(7))}
FILLER = r"^(?:(?:hey|ok|okay|please|can you|could you|would you|will you|i want you to|i need you to|go ahead and)\b ?)+"


def _clean_label(s):
    s = re.sub(r"^(?:the|a|an|my)\s+", "", s.strip())
    s = re.sub(r"\s+(?:please|thanks|thank you)$", "", s)
    return s.strip()


def _strip(t, span):
    return (t[:span[0]] + " " + t[span[1]:]).strip()


# "announce everywhere, time for bed", "announce to the kids' rooms ...", "announce dinner's ready"
ANNOUNCE = re.compile(r"^\W*(?:(?:please|can you|could you|would you)\W+)?(?:make\W+an?\W+)?announce(?:d|ment)?\b\W*(?:(?:to|in|on)\W+)?(.*)$", re.I | re.S)
# "tell La Casa dinner is ready" (not "tell me the time", "tell a joke", "tell a riddle")
TELL = re.compile(r"^\W*(?:(?:please|can you|could you|would you)\W+)?tell\W+(?!(?:me|us|you|the time|a joke|a riddle|another joke|another riddle)\b)(\w.*)$", re.I | re.S)


def parse(text, now, name=""):
    """What was asked. When the whole of it means nothing but one of its sentences does ("Thanks,
    Jeeves. Stop." heard as "Thanks for boys. Stop."), the last sentence that means something wins."""
    r = _parse(text, now, name)
    if r["kind"] == "unknown":
        parts = [p for p in re.split(r"(?<=[.!?])\s+", text.strip()) if p.strip()]
        for part in reversed(parts if len(parts) > 1 else []):
            q = _parse(part, now, name)
            if q["kind"] != "unknown":
                q["heard"] = text
                return q
        if re.fullmatch(r"\W*(?:(?:ok(?:ay)?|great|cool|lovely|perfect|nice)\W+)?(?:thanks|thank you|cheers)\b.*", text.strip(), re.I) \
                and len(text.split()) <= 5:
            return {"kind": "thanks", "heard": text}
    return r


def _parse(text, now, name=""):
    t = W.normalise(text)
    for n in (name or "").lower().split("|"):
        n = n.strip()
        if n:
            t = re.sub(r"^(?:hey |ok |okay )?%s\b ?" % re.escape(n), "", t)
    t = re.sub(FILLER, "", t).strip()
    t = re.sub(r"\s+(?:please|thanks|thank you)$", "", t).strip()
    if not t:
        return {"kind": "unknown", "heard": text}
    bare = text                         # the request as written, without "Jeeves," in front
    for n in (name or "").lower().split("|"):
        if n.strip():
            bare = re.sub(r"^\W*(?:hey |ok |okay )?%s\b\W*" % re.escape(n.strip()), "", bare, flags=re.I)
    m = TELL.match(bare)                # a message for another Assistant: its words are its own
    if m:
        return {"kind": "tell", "rest": m.group(1).strip(), "heard": text}
    m = ANNOUNCE.match(bare)            # the same, to a place or everywhere
    if m:
        return {"kind": "announce", "rest": m.group(1).strip(), "heard": text}
    sp = _spell(text) or calc.parse(bare)
    if sp:
        sp["heard"] = text
        return sp
    for f in (_stop, _fun, _music, _list, _cancel, _left, _timer, _schedule, _remind_every, _remind, _alarm, _weather, _play,
              _clock):
        r = f(t, now)
        if r:
            r.setdefault("heard", text)
            return r
    return {"kind": "unknown", "heard": text}


def _stop(t, now):
    # 'never mind': it closes quietly (and stops an alarm that's ringing)
    if re.fullmatch(r"(cancel|cancel that|cancel it|never ?mind|forget it|nothing|no thanks|no thank you|thats all|"
                    r"thats it|ignore that|sorry)", t):
        return {"kind": "dismiss"}
    if re.fullmatch(r"(stop|stop it|stop that|silence|quiet|be quiet|shut up|enough|dismiss|turn it off|ok stop|thats enough|i heard you|got it)", t):
        return {"kind": "stop"}
    m = re.fullmatch(r"snooze(?: (?:it|that))?(?: for (.+))?", t)
    if m:
        d = W.find_duration(m.group(1) or "") if m.group(1) else None
        return {"kind": "snooze", "seconds": d[0] if d else 9 * 60}
    return None


def _fun(t, now):
    if re.fullmatch(r"(?:(?:tell|give|say|share) (?:me |us )?(?:a |another )?joke|joke|another joke|make me laugh)", t):
        return {"kind": "joke"}
    if re.fullmatch(r"(?:(?:tell|give|ask|say|share) (?:me |us )?(?:a |another )?riddle|riddle|another riddle)", t):
        return {"kind": "riddle"}
    if re.fullmatch(r"(?:another(?: (?:one|1))?|next(?: (?:one|1))?|(?:one|1) more|tell (?:me |us )?another(?: (?:one|1))?|what(?:s| is) the next (?:one|1))", t):
        return {"kind": "another"}
    if re.search(r"\b(?:i give up|give up|what(?:s| is) the answer|ready for the answer|tell (?:me |us )the answer|reveal(?: the answer)?)\b", t) \
            or re.fullmatch(r"(?:the )?answer", t):
        return {"kind": "riddle_answer"}
    return None


def _music(t, now):
    if re.fullmatch(r"(pause|pause (the )?(music|song|it)|stop (the )?(music|song|playing))", t):
        return {"kind": "music", "action": "pause"}
    if re.fullmatch(r"(resume|unpause|unpause it|continue|continue playing|resume playing|resume (the )?(music|song)|"
                    r"keep playing|play again|play|play it|play (the )?music|start (the )?music( again)?)", t):
        return {"kind": "music", "action": "resume"}
    if re.fullmatch(r"(next|skip|next (song|track)|skip (this|this song|the song|track))", t):
        return {"kind": "music", "action": "next"}
    if re.fullmatch(r"(previous|go back|previous (song|track)|last song|back)", t):
        return {"kind": "music", "action": "previous"}
    return None


def _list(t, now):
    if re.search(r"\b(what|which|list|tell me|read)\b.*\b(timers?|reminders?|alarms?|schedules?)\b", t) and \
            not re.search(r"\b(cancel|delete|remove|stop)\b", t) and not re.search(r"\bleft\b", t):
        if re.search(r"\btimers?\b", t) and not re.search(r"\b(reminders?|alarms?|schedules?)\b", t):
            return {"kind": "list", "what": "timers"}
        if re.search(r"\btimers?\b", t):
            return {"kind": "list", "what": "all"}
        return {"kind": "list", "what": "reminders"}
    return None


def _cancel(t, now):
    m = re.match(r"(?:cancel|delete|remove|clear|turn off|stop|forget)( all)?(?: (?:of )?(?:the|my))? ?(.*)$", t)
    if m and re.search(r"\btimers?\b", m.group(2)):
        label = _clean_label(re.sub(r"\btimers?\b", "", m.group(2)))
        label = re.sub(r"^(?:for|called|named)\s+", "", label)
        if m.group(1) or re.fullmatch(r"(all|every|all of them|all the)?", label):
            return {"kind": "timer_cancel", "label": None, "all": bool(m.group(1) or label)}
        d = W.find_duration(label)
        return {"kind": "timer_cancel", "label": None if d else (label or None), "seconds": d[0] if d else None,
                "all": False}
    if m and re.search(r"\b(reminders?|alarms?|schedules?)\b", m.group(2)):
        body = m.group(2)
        plural = bool(re.search(r"\b(reminders|alarms|schedules|both|all|every)\b", body))
        at = W.find_time(body)
        if at:                                  # 'cancel both of my 5 pm reminders', 'cancel my 7:30 alarm'
            (h, mi, known), (a, b) = at
            body = body[:a] + " " + body[b:]
            rest = re.sub(r"\b(reminders?|alarms?|schedules?)\b", " ", body)
            rest = re.sub(r"^(?:(?:both|all|every|of|my|the|at|for)\s+)+", "", " ".join(rest.split()) + " ").strip()
            rest = _clean_label(re.sub(r"^\s*(?:about|to|that|called)\s+", "", rest))
            rest = re.sub(r"^(?:about|to|that|called)\s+", "", rest)
            return {"kind": "reminder_cancel", "text": rest or None, "at": [h, mi, known], "all": plural}
        rest = re.sub(r"\b(reminders?|alarms?|schedules?)\b", "", m.group(2))
        rest = _clean_label(re.sub(r"^\s*(?:about|for|to|that|called)\s+", "", rest.strip()))
        rest = re.sub(r"^(?:about|for|to|that|called)\s+", "", rest)
        if m.group(1) or rest in ("all", "every", ""):
            return {"kind": "reminder_cancel", "text": None, "all": bool(m.group(1)) or rest in ("all", "every")}
        return {"kind": "reminder_cancel", "text": rest, "all": False}
    m = re.match(r"(?:stop|quit|dont keep) reminding me(?: (?:to|about|that))? ?(.*)$", t)
    if m:
        return {"kind": "reminder_cancel", "text": _clean_label(m.group(1)) or None, "all": False}
    return None


def _left(t, now):
    if re.search(r"\b(how (much|long)|whats left|what is left|time left|how many minutes)\b", t) and \
            re.search(r"\b(left|remaining|timers?|to go)\b", t) and not re.search(r"\bremind", t):
        m = re.search(r"\b(?:on|for) (?:the |my )?(.+?) timer\b", t) or re.search(r"\bthe (.+?) timer\b", t)
        label = _clean_label(m.group(1)) if m else None
        return {"kind": "timer_left", "label": label or None}
    return None


def _timer(t, now):
    if not re.search(r"\b(timer|countdown|count down)\b", t) and not re.match(r"(?:set|start) (?:it )?for\b", t):
        return None
    d = W.find_duration(t)
    if not d:
        if re.match(r"(?:set|start|make)\b", t):
            return {"kind": "timer", "seconds": None, "label": None}
        return None
    seconds, span = d
    before = re.sub(r"\b(?:for|of|lasting)\s*$", "", t[:span[0]])     # 'timer for' + the length
    rest = re.sub(r"\s+", " ", before + " " + t[span[1]:]).strip()
    label = None
    m = re.search(r"\b(?:called|named|labelled|labeled)\s+(.+?)(?:\s+timer)?$", rest) or \
        re.search(r"\bfor\s+(?:the\s+|my\s+)?(.+?)(?:\s+timer)?$", rest)
    if m and not re.fullmatch(r"(a|an|the|me)", m.group(1)):
        label = m.group(1)
    else:
        m = re.search(r"(?:^|\b(?:set|start|make)\s+(?:an?\s+|the\s+|my\s+)?)([a-z ]+?)\s+timer\b", rest)
        if m and not re.search(r"\b(set|start|make|a|an|timer)$", m.group(1)):
            label = m.group(1)
    if label:
        label = _clean_label(re.sub(r"\b(timer|set|start|a|an)\b", " ", label))
        label = re.sub(r"\s+", " ", label).strip() or None
    return {"kind": "timer", "seconds": seconds, "label": label}


def _what(t):
    """What the reminder says: after 'to', 'about' or 'that' in what's left of the request."""
    t = re.sub(r"^(?:remind me|set (?:a |an )?reminder|create (?:a |an )?reminder|add (?:a |an )?reminder|reminder)\b", "", t).strip()
    m = re.search(r"(?:^|\s)(?:to|about|that|of)\s+(.+)$", t)
    if m:
        s = m.group(1)
    else:
        s = re.sub(r"^(?:at|on|for|in)\s+", "", t)
    s = re.sub(r"\s+(?:at|on|in|for|by)$", "", s.strip())
    return _clean_label(s) or None


def _remove_times(t):
    for f in (W.find_duration, W.find_time):
        r = f(t)
        while r:
            t = _strip(t, r[1])
            t = re.sub(r"\b(?:in|at|for|by|after)\s+(?=\s|$)", " ", t)
            r = f(t)
    d = W.find_day(t)
    while d:
        t = _strip(t, d[2])
        d = W.find_day(t)
    t = re.sub(r"\b(in the (morning|evening|afternoon)|tonight|oclock|from now)\b", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _remind(t, now):
    if not re.search(r"\bremind(er)?\b", t):
        return None
    text = _what(_remove_times(t))
    d = W.find_duration(t)
    if d and re.search(r"\b(in|after)\s+" + re.escape(t[d[1][0]:d[1][1]]), t):
        import datetime as dt
        return {"kind": "remind", "text": text, "when": now + dt.timedelta(seconds=d[0])}
    tm = W.find_time(t)
    day = W.find_day(t)
    if tm:
        (h, m, known), _ = tm
        when = W.next_at(now, h, m, known, day[:2] if day else None)
        return {"kind": "remind", "text": text, "when": when}
    if d:
        import datetime as dt
        return {"kind": "remind", "text": text, "when": now + dt.timedelta(seconds=d[0])}
    if day:
        when = W.next_at(now, 9, 0, True, day[:2])
        return {"kind": "remind", "text": text, "when": when, "guessed_time": True}
    return {"kind": "remind", "text": text, "when": None}


def _alarm(t, now):
    if not re.search(r"\balarm\b", t) or not re.search(r"\b(set|wake|make|create|alarm for|alarm at)\b", t):
        if not re.match(r"wake me( up)?\b", t):
            return None
    tm = W.find_time(t)
    day = W.find_day(t)
    if tm:
        (h, m, known), _ = tm
        return {"kind": "remind", "text": None, "alarm": True, "when": W.next_at(now, h, m, known, day[:2] if day else None)}
    d = W.find_duration(t)
    if d:
        import datetime as dt
        return {"kind": "remind", "text": None, "alarm": True, "when": now + dt.timedelta(seconds=d[0])}
    return {"kind": "remind", "text": None, "alarm": True, "when": None}


def _days_rule(t):
    """'every tuesday', 'every tuesday and friday', 'on weekdays', 'every day', 'daily',
    'every month on the 1st', 'on the 15th of every month': (rule, span) or None."""
    m = re.search(r"\b(?:every month on the|on the|the) (\d{1,2})th(?: of)? every month\b|\bevery month on the (\d{1,2})th\b|\bmonthly on the (\d{1,2})th\b", t)
    if m:
        day = int(next(g for g in m.groups() if g))
        return {"monthly": day}, m.span()
    dn = "|".join(W.DAYS)
    m = re.search(r"\b(?:every|on|each)\s+((?:(?:%s)s?(?:,?\s*(?:and\s+)?)?)+)" % dn, t)
    if m and re.search(r"\bevery|each|s\b", m.group(0)):
        days = sorted({W.DAYS.index(d) for d in re.findall(dn, m.group(1))})
        return {"days": days}, m.span()
    m = re.search(r"\b(?:every|on|each)\s+(weekdays?|weekends?|day|morning|evening|night)\b|\b(daily)\b|\b(%s)s\b" % dn, t)
    if m:
        if m.group(3):
            return {"days": [W.DAYS.index(m.group(3))]}, m.span()
        key = m.group(1) or "day"
        return {"days": DAYSET[key]}, m.span()
    return None


def _schedule(t, now):
    if not re.search(r"\bremind|\breminder|\balarm\b", t):
        return None
    if re.search(r"\bevery \d+(?:\.\d+)? ?(seconds?|minutes?|hours?|mins?|hrs?)\b|\bevery (minute|hour|half hour)\b", t):
        return None
    r = _days_rule(t)
    if not r:
        return None
    rule, span = r
    rest = _strip(t, span)
    tm = W.find_time(rest)
    if tm:
        (h, m, known), _ = tm
        if not known and h < 12:
            # said without am / pm: evening words make it pm; 1 to 6 o'clock is taken as the afternoon
            if re.search(r"\b(evening|night|afternoon)\b", t) or (1 <= h <= 6 and not re.search(r"\bmorning\b", t)):
                h += 12
    else:
        h, m = {"morning": (8, 0), "evening": (19, 0), "night": (21, 0)}.get(
            next((k for k in ("morning", "evening", "night") if re.search(r"\b%s\b" % k, t)), ""), (9, 0))
    text = None if re.search(r"\balarm\b", t) and not re.search(r"\bremind", t) else _what(_remove_times(rest))
    rule["time"] = [h, m]
    return {"kind": "schedule", "text": text, "rule": rule}


def _remind_every(t, now):
    if not re.search(r"\bremind", t):
        return None
    m = re.search(r"\bevery (\d+(?:\.\d+)?|half an?|other)? ?(seconds?|minutes?|hours?|mins?|hrs?|half hour)\b", t)
    if not m:
        return None
    n, unit = m.group(1), m.group(2)
    if unit == "half hour":
        every = 1800
    else:
        unit = re.sub(r"s$", "", unit)
        unit = {"min": "minute", "hr": "hour", "sec": "second"}.get(unit, unit)
        k = 2 if n == "other" else (0.5 if n and n.startswith("half") else float(n or 1))
        every = k * W.UNIT_SECONDS[unit]
    rest = _strip(t, m.span())
    until = None
    mu = re.search(r"\buntil (.+)$", rest)
    if mu:
        tm = W.find_time(mu.group(1))
        if tm:
            (h, mi, known), _ = tm
            until = W.next_at(now, h, mi, known)
        rest = rest[:mu.start()]
    mf = re.search(r"\bfor (?:the next )?", rest)
    fd = W.find_duration(rest[mf.end():]) if mf else None
    if fd and fd[1][0] == 0:
        import datetime as dt
        until = now + dt.timedelta(seconds=fd[0])
        rest = rest[:mf.start()] + " " + rest[mf.end() + fd[1][1]:]
    start = None
    ms = re.search(r"\b(?:starting|from|beginning) (?:at )?(.+)$", rest)
    if ms and W.find_time(ms.group(1)):
        (h, mi, known), _ = W.find_time(ms.group(1))
        start = W.next_at(now, h, mi, known)
        rest = rest[:ms.start()]
    return {"kind": "remind_every", "text": _what(_remove_times(rest)), "every": every, "until": until, "start": start}


SHUFFLE = [r"^shuffle\s+(?:some\s+|the\s+)?(?:songs?|music|tracks|stuff)?\s*(?:by|from)?\s*(.+)$",
           r"^(?:play|put on)\s+(?:me\s+)?(?:some\s+)?(?:songs?|music|tracks|stuff)\s+(?:by|from)\s+(.+)$",
           r"^(?:play|put on)\s+(?:me\s+)?(?:a few|some)\s+(?!music$|songs?$|tunes$)(.+)$",
           r"^(?:play|put on)\s+(?:me\s+)?(.+?)\s+on shuffle$"]


def _play(t, now):
    if re.search(r"\b(?:more (?:music|songs?|tracks?|stuff) (?:by|from) (?:this|the same) (?:artist|band|group|singer)|"
                 r"more (?:by|from) (?:this|the same) (?:artist|band|group|singer)|"
                 r"shuffle (?:this|the same) (?:artist|band|group|singer)|"
                 r"more like this)\b", t):
        return {"kind": "more_by_artist"}
    for pat in SHUFFLE:
        m = re.match(pat, t)
        if m:
            who = re.sub(r"^(?:the\s+)?(?:band|artist|group|singer)\s+", "", m.group(1)).strip()
            who = re.sub(r"\s+(?:songs|music)$", "", who)
            if who and who not in ("music", "songs", "it", "something", "anything"):
                return {"kind": "shuffle", "artist": who}
    m = re.match(r"(?:play|played|plays|put on|start playing|queue up|listen to|i want to (?:hear|listen to))\s+(?:me\s+)?(?:the song\s+|a song called\s+|the album\s+)?(.+)$", t)
    if not m:
        return None
    q = re.sub(r"\s+(?:on|from|in) (?:youtube music|youtube|you tube music|you tube)$", "", m.group(1)).strip()
    if q in ("music", "some music", "songs", "some songs", "something", "some tunes", "tunes", "the music"):
        return {"kind": "music", "action": "resume"}
    return {"kind": "play", "query": q} if q else None


def _weather(t, now):
    """'what's the weather tomorrow', 'will it rain on saturday', 'how cold is it today', 'do I need an
    umbrella', 'what's the forecast for the day after tomorrow': the day, as days from today."""
    if not re.search(r"\b(weather|forecast|rain(?:ing|y)?|umbrella|raincoat|coat|temperature|degrees|"
                     r"how (?:cold|warm|hot)|snow(?:ing)?|drizzle|showers?|wet|dry)\b", t):
        return None
    if re.search(r"\bremind\b|\bevery\b", t):
        return None
    day = 0
    d = W.find_day(t)
    if d:
        kind, value, _span = d
        if kind == "offset":
            day = value
        else:
            day = (value - now.weekday()) % 7
            if day == 0 and re.search(r"\bnext\b", t):
                day = 7
    elif re.search(r"\bthis weekend\b|\bweekend\b", t):
        day = (5 - now.weekday()) % 7          # Saturday
    elif re.search(r"\bin (\w+) days?\b", t):
        m = re.search(r"\bin (\d+) days?\b", W.normalise(t))
        day = int(m.group(1)) if m else 0
    hour = None
    tm = W.find_time(t)
    if tm:
        (h, mins, known), _span = tm
        h = (h + (1 if mins >= 30 else 0)) % 24
        if not known and 1 <= h < 12:
            # 'at 9' without am or pm: the next one to come, when it's today; else the evening ones
            if (day == 0 and h <= now.hour) or h <= 6:
                h += 12
        hour = h
    return {"kind": "weather", "day": day, "hour": hour}


SPELL = [r"\bhow (?:do|would|should|can) (?:you|i|we|one) spell\b(?: the word)?(?P<w>.+)",
         r"\bhow (?:is|are|'s) (?:the word )?(?P<w>.+?) spelled\b",
         r"\bhow (?:is|are|'s) (?:the word )?(?P<w>.+?) spelt\b",
         r"\b(?:what is|what's|whats) the spelling (?:of|for)(?: the word)?(?P<w>.+)",
         r"^(?:(?:can|could|would|will) you |please )?spell(?: out)?(?: the word| for me)?(?P<w>.+)"]


def _spell(text):
    """'how do you spell serendipitous', 'spell necessary', 'how is rhythm spelled': the word(s) as
    Whisper wrote them (it spells what it hears), letters only, numbers left as they were said."""
    low = re.sub(r"^[^a-z]*(?:hey |ok |okay )?[a-z]+[,.!]\s+", "", text.lower().strip()) \
        if re.match(r"^\W*(?:hey |ok |okay )?[a-z]+[,.!]\s", text.lower().strip()) else text.lower().strip()
    for pat in SPELL:
        m = re.search(pat, low)
        if not m:
            continue
        w = re.sub(r"\s+(?:please|for me|thanks|thank you)\W*$", "", m.group("w"))
        w = re.sub(r"[^a-z' -]", " ", w)
        w = re.sub(r"^\s*(?:the word|word)\s+", "", w)
        w = " ".join(w.replace("'", "").replace("-", " ").split())
        if w in ("it", "that", "this", "it out", "that out", "this out", "something", "a word", "words"):
            return {"kind": "spell", "word": None}
        if w and len(w.split()) <= 4:
            return {"kind": "spell", "word": w}
    return None


def _clock(t, now):
    if re.search(r"\bwhat(?:s| is)? (?:the )?time\b|\bwhat time is it\b|\btell me the time\b", t):
        return {"kind": "time"}
    if re.search(r"\bwhat(?:s| is)? (?:the |todays )?date\b|\bwhat day is (?:it|today)\b|\bwhats today\b", t):
        return {"kind": "date"}
    return None
