"""Spoken numbers, lengths of time, clock times and days, as Whisper writes them down ("10 minutes",
"ten minutes", "7 p.m.", "half past seven", "next Tuesday"). Pure functions: no GTK, no audio."""
import datetime as dt
import re

UNITS = {"zero": 0, "oh": 0, "one": 1, "a": 1, "an": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
         "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
         "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19}
TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fourty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
        "eighty": 80, "ninety": 90}
ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8,
            "ninth": 9, "tenth": 10, "eleventh": 11, "twelfth": 12, "thirteenth": 13, "fourteenth": 14,
            "fifteenth": 15, "sixteenth": 16, "seventeenth": 17, "eighteenth": 18, "nineteenth": 19,
            "twentieth": 20, "thirtieth": 30}
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
UNIT_SECONDS = {"second": 1, "sec": 1, "minute": 60, "min": 60, "hour": 3600, "hr": 3600, "day": 86400}


def normalise(text):
    """Lower case, the way the parser wants it: "p.m." -> "pm", "7.30" -> "7:30", number words ->
    digits, punctuation dropped (but ':' inside a time kept)."""
    t = text.lower().strip()
    t = t.replace("’", "'")
    t = re.sub(r"\b([ap])\.\s?m\.?", r"\1m", t)
    t = re.sub(r"(\d)\s*([ap])m\b", r"\1 \2m", t)
    t = re.sub(r"(\d{1,2})\.(\d{2})\b", r"\1:\2", t)
    t = re.sub(r"\b(\d{1,2})(\d{2}) ?([ap]m)\b", r"\1:\2 \3", t)        # Whisper's '730 pm'
    t = re.sub(r"\b(at|by|until|till) (\d{1,2})(\d{2})\b", r"\1 \2:\3", t)   # 'at 730'
    t = re.sub(r"\btill\b", "until", t)
    t = re.sub(r"o'clock", " oclock", t)
    t = re.sub(r"(\d+)(st|nd|rd|th)\b", r"\1th", t)
    t = re.sub(r"(\d+)-(minute|hour|second|day)s?\b", r"\1 \2", t)
    t = re.sub(r"[^\w:' ]+", " ", t)
    t = t.replace("'", "")
    t = words_to_digits(t)
    return re.sub(r"\s+", " ", t).strip()


def words_to_digits(t):
    """'twenty five minutes' -> '25 minutes'; 'a minute' stays (the parser reads 'a' / 'an' itself);
    'twenty first' -> '21th'."""
    out, i, w = [], 0, t.split()
    while i < len(w):
        x = w[i]
        if x in TENS or (x in UNITS and x not in ("a", "an", "oh")):
            n = TENS.get(x, UNITS.get(x))
            j = i + 1
            if x in TENS and j < len(w) and w[j] in UNITS and w[j] not in ("a", "an", "oh") and UNITS[w[j]] < 10:
                n += UNITS[w[j]]
                j += 1
            elif x in TENS and j < len(w) and w[j] in ORDINALS and ORDINALS[w[j]] < 10:
                out.append("%dth" % (n + ORDINALS[w[j]]))
                i = j + 1
                continue
            if j < len(w) and w[j] == "hundred":
                n *= 100
                j += 1
            out.append(str(n))
            i = j
            continue
        if x in ORDINALS:
            out.append("%dth" % ORDINALS[x])
            i += 1
            continue
        out.append(x)
        i += 1
    return " ".join(out)


_NUM = r"(\d+(?:\.\d+)?|a|an|half an?|a half)"
_UNIT = r"(seconds?|secs?|minutes?|mins?|hours?|hrs?|days?)"


def _num(s):
    s = s.strip()
    if s in ("a", "an"):
        return 1.0
    if s.startswith("half") or s == "a half":
        return 0.5
    return float(s)


def find_duration(t):
    """The first length of time in normalised text: (seconds, (start, end)) or None.
    '10 minutes', '1 hour and 30 minutes', 'an hour and a half', 'half an hour', '90 seconds',
    '2 and a half hours', '1:30' is not a length (that's a clock time)."""
    m = re.search(r"\bhalf an? (hour|minute)\b", t)
    if m:
        return UNIT_SECONDS[m.group(1)] * 0.5, m.span()
    pat = re.compile(r"\b%s(?: and a half)? %s\b" % (_NUM, _UNIT))
    m = pat.search(t)
    if not m:
        return None
    total, start, end = 0.0, m.start(), m.end()
    while m:
        n = _num(m.group(1))
        if "and a half" in m.group(0):
            n += 0.5
        unit = re.sub(r"s$", "", m.group(2))
        unit = {"sec": "second", "min": "minute", "hr": "hour"}.get(unit, unit)
        total += n * UNIT_SECONDS[unit]
        end = m.end()
        rest = t[end:]
        tail = re.match(r" and a half\b", rest)
        if tail:
            total += 0.5 * UNIT_SECONDS[unit]
            end += tail.end()
            rest = t[end:]
        nxt = re.match(r"(?: and)? " + pat.pattern, rest)
        m = pat.search(t, end) if nxt else None
    return total, (start, end)


def say_duration(seconds):
    """'10 minutes', '1 hour and 5 minutes', '45 seconds'."""
    s = int(round(seconds))
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    parts = []
    if h:
        parts.append("%d hour%s" % (h, "" if h == 1 else "s"))
    if m:
        parts.append("%d minute%s" % (m, "" if m == 1 else "s"))
    if s and not h:
        parts.append("%d second%s" % (s, "" if s == 1 else "s"))
    if not parts:
        return "0 seconds"
    return " and ".join([", ".join(parts[:-1]), parts[-1]]) if len(parts) > 1 else parts[0]


def find_time(t):
    """The first clock time in normalised text: ((hour, minute, ampm_known), (start, end)) or None.
    '7 pm', '7:30 pm', '19:00', 'at 7', 'noon', 'midnight', 'half past 7', 'quarter to 8',
    '7 in the evening', '7 oclock'."""
    for word, hm in (("noon", (12, 0)), ("midday", (12, 0)), ("midnight", (0, 0))):
        m = re.search(r"\b%s\b" % word, t)
        if m:
            return (hm[0], hm[1], True), m.span()
    m = re.search(r"\b(half past|quarter past|quarter to|(\d+) (?:minutes? )?(?:past|to)) (\d{1,2})(?: oclock)?(?: (am|pm))?\b", t)
    if m:
        h = int(m.group(3))
        kind = m.group(1)
        if kind == "half past":
            mins = 30
        elif kind == "quarter past":
            mins = 15
        elif kind == "quarter to":
            mins, h = 45, h - 1
        elif kind.endswith("past"):
            mins = int(m.group(2))
        else:
            mins, h = 60 - int(m.group(2)), h - 1
        h %= 24
        return _ampm(h, mins, m.group(4), t[m.end():]), m.span()
    m = re.search(r"\b(?:at |by |for )?(\d{1,2}):(\d{2})(?: (am|pm))?\b", t)
    if m:
        return _ampm(int(m.group(1)), int(m.group(2)), m.group(3), t[m.end():]), m.span()
    m = re.search(r"\b(?:at |by |for )?(\d{1,2})(?: oclock)?(?: (am|pm))\b", t)
    if m:
        return _ampm(int(m.group(1)), 0, m.group(2), t[m.end():]), m.span()
    m = re.search(r"\b(?:at|by) (\d{1,2})(?: oclock)?\b(?! (?:seconds?|minutes?|hours?|days?|mins?|hrs?)\b)", t)
    if m:
        return _ampm(int(m.group(1)), 0, None, t[m.end():]), m.span()
    m = re.search(r"\b(\d{1,2}) oclock\b", t)
    if m:
        return _ampm(int(m.group(1)), 0, None, t[m.end():]), m.span()
    return None


def _ampm(h, mins, ap, after):
    if ap is None:
        if re.match(r" (in the )?(evening|night|afternoon|tonight)\b", after):
            ap = "pm"
        elif re.match(r" (in the )?morning\b", after):
            ap = "am"
    if ap == "pm" and h < 12:
        h += 12
    elif ap == "am" and h == 12:
        h = 0
    return (h % 24, mins, ap is not None or h > 12 or h == 0)


def find_day(t):
    """'today', 'tonight', 'tomorrow', '(on|next|this) tuesday': (kind, value, (start, end)) or None.
    kind is 'offset' (days from today) or 'weekday' (0 = Monday)."""
    m = re.search(r"\b(today|tonight|this evening|this afternoon|this morning)\b", t)
    if m:
        return "offset", 0, m.span()
    m = re.search(r"\b(the day after tomorrow|tomorrow)\b", t)
    if m:
        return "offset", 2 if "after" in m.group(1) else 1, m.span()
    m = re.search(r"\b(?:on |next |this )?(%s)\b" % "|".join(DAYS), t)
    if m:
        return "weekday", DAYS.index(m.group(1)), m.span()
    return None


def next_at(now, hour, minute, ampm_known, day=None):
    """The next moment that matches: a clock time, perhaps on a given day. A time said without
    am / pm ('at 7') is the next 7 o'clock, morning or evening, whichever comes first."""
    candidates = [hour] if ampm_known else sorted({hour % 12, hour % 12 + 12})
    best = None
    for h in candidates:
        if day is None:
            base = now.replace(hour=h, minute=minute, second=0, microsecond=0)
            if base <= now:
                base += dt.timedelta(days=1)
        elif day[0] == "offset":
            base = (now + dt.timedelta(days=day[1])).replace(hour=h, minute=minute, second=0, microsecond=0)
            if base <= now:
                continue
        else:
            ahead = (day[1] - now.weekday()) % 7
            base = (now + dt.timedelta(days=ahead)).replace(hour=h, minute=minute, second=0, microsecond=0)
            if base <= now:
                base += dt.timedelta(days=7)
        if best is None or base < best:
            best = base
    if best is None:            # 'today at 7am' said at noon: tomorrow is meant
        h = candidates[-1]
        best = (now + dt.timedelta(days=1)).replace(hour=h, minute=minute, second=0, microsecond=0)
    return best


def say_time(when, now=None):
    """'7 pm', '7:30 am', 'tomorrow at 7 pm', 'on Tuesday at 7 pm'."""
    h, m = when.hour, when.minute
    ap = "am" if h < 12 else "pm"
    h12 = h % 12 or 12
    clock = ("%d %s" % (h12, ap)) if m == 0 else ("%d:%02d %s" % (h12, m, ap))
    if h == 12 and m == 0:
        clock = "noon"
    elif h == 0 and m == 0:
        clock = "midnight"
    if now is None:
        return clock
    days = (when.date() - now.date()).days
    if days == 0:
        return clock
    if days == 1:
        return "tomorrow at " + clock
    if days < 7:
        return "on %s at %s" % (DAYS[when.weekday()].capitalize(), clock)
    return "on %s at %s" % (when.strftime("%B %-d"), clock)
