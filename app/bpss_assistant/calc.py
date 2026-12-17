"""Sums, unit conversions and currency.

parse(text) -> {'kind': 'math' | 'units' | 'money', ...} or None, from the request as Whisper wrote it;
answer(it, now) -> what to say. Sums and units are worked out here; currency uses the European Central
Bank's daily rates through Frankfurter (free, no account): only the two currency codes are sent.
Spoken sums are read by a small parser of numbers and operators, never run as code."""
import datetime as dt
import json
import math
import re
import threading
import time
import urllib.request

from . import words as W

RATES = "https://api.frankfurter.dev/v1/latest?"
AGENT = "BPSS-Assistant"

# ---------------------------------------------------------------- the request, tidied
LEAD = r"^(?:(?:hey|ok|okay|so|um|uh|please|and)\s+)*(?:(?:can|could|would|will) you\s+)?" \
       r"(?:tell me\s+)?(?:what(?:'s| is| are| does| do)?|whats|how much (?:is|are|does)?|calculate|compute|" \
       r"work out|figure out|convert|change|how many)?\s*"


def _tidy(text):
    t = text.lower().strip().replace("’", "'")
    t = re.sub(r"^[^,.!?]{1,20}[,.!?]\s+(?=\S)", lambda m: "" if len(m.group(0).split()) <= 2 else m.group(0), t)
    t = re.sub(r"(\d),(\d{3})\b", r"\1\2", t)
    t = re.sub(r"(\d),(\d{3})\b", r"\1\2", t)
    for sym, word in (("$", "dollars"), ("€", "euros"), ("£", "pounds"), ("¥", "yen")):
        t = re.sub(r"%s\s?(\d+(?:\.\d+)?)" % re.escape(sym), r"\1 %s" % word, t)
    t = re.sub(r"(\d)\s*%", r"\1 percent", t)
    t = re.sub(r"(\d)\s*°\s*([cf])\b", r"\1 degrees \2", t)
    t = t.replace("×", " times ").replace("÷", " divided by ").replace("−", "-")
    t = re.sub(r"[?!]+$", "", t).strip().rstrip(".")
    t = re.sub(r"\s+(?:please|for me|thanks|thank you)$", "", t)
    return W.words_to_digits(t)


# ---------------------------------------------------------------- sums
OPS = [(r"\bmultiplied by\b", " * "), (r"\btimes\b", " * "), (r"(?<=\d)\s*[x\*]\s*(?=\d)", " * "),
       (r"\bdivided by\b", " / "), (r"\bover\b", " / "), (r"\bplus\b", " + "), (r"\bminus\b", " - "),
       (r"\btake away\b", " - "), (r"\bto the power of\b", " ^ "), (r"\bto the (\d+)(?:th|st|nd|rd)?(?: power)?\b", r" ^ \1"),
       (r"\bsquared\b", " ^ 2"), (r"\bcubed\b", " ^ 3"), (r"\bthe square root of\b", " sqrt "),
       (r"\bsquare root of\b", " sqrt "), (r"\bsquare root\b", " sqrt ")]


def _sum(t):
    s = re.sub(LEAD, "", t).strip()
    s = re.sub(r"\s*(?:equal|equals|is)$", "", s)
    s = re.sub(r"^(?:the answer to|the result of)\s+", "", s)
    s = re.sub(r"(\d+(?:\.\d+)?) percent of\b", r"(\1 / 100) *", s)
    for pat, rep in OPS:
        s = re.sub(pat, rep, s)
    s = s.replace("-", " - ").strip()
    if not re.fullmatch(r"[\d\.\s\+\-\*/\^\(\)]*(?:sqrt[\d\.\s\+\-\*/\^\(\)]*)*", s):
        return None
    toks = re.findall(r"\d+(?:\.\d+)?|sqrt|[\+\-\*/\^\(\)]", s)
    if not any(x in toks for x in ("+", "-", "*", "/", "^", "sqrt")) or not any(re.match(r"\d", x) for x in toks):
        return None
    return toks


class _Parser:
    """expr := term (('+'|'-') term)*;  term := power (('*'|'/') power)*;
    power := unary ('^' power)?;  unary := '-' unary | 'sqrt' unary | atom;  atom := number | '(' expr ')'"""

    def __init__(self, toks):
        self.t, self.i = toks, 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self):
        self.i += 1
        return self.t[self.i - 1]

    def expr(self):
        v = self.term()
        while self.peek() in ("+", "-"):
            v = v + self.term() if self.take() == "+" else v - self.term()
        return v

    def term(self):
        v = self.power()
        while self.peek() in ("*", "/"):
            if self.take() == "*":
                v *= self.power()
            else:
                d = self.power()
                if d == 0:
                    raise ZeroDivisionError
                v /= d
        return v

    def power(self):
        v = self.unary()
        if self.peek() == "^":
            self.take()
            e = self.power()
            if abs(e) > 1000 or abs(v) > 1e6 and e > 50:
                raise OverflowError
            v = v ** e
        return v

    def unary(self):
        p = self.peek()
        if p == "-":
            self.take()
            return -self.unary()
        if p == "+":
            self.take()
            return self.unary()
        if p == "sqrt":
            self.take()
            x = self.unary()
            if x < 0:
                raise ValueError
            return math.sqrt(x)
        return self.atom()

    def atom(self):
        p = self.take() if self.peek() is not None else None
        if p == "(":
            v = self.expr()
            if self.take() != ")":
                raise ValueError
            return v
        if p and re.match(r"\d", p):
            return float(p)
        raise ValueError


def evaluate(toks):
    p = _Parser(toks)
    v = p.expr()
    if p.peek() is not None:
        raise ValueError
    if isinstance(v, complex) or math.isinf(v) or math.isnan(v):
        raise OverflowError
    return v


def say_number(x, places=None):
    """23.4783 -> '23.48'; 946.353 -> '946'; 1234567 -> '1,234,567'; -3 -> 'minus 3'."""
    if places is None:
        a = abs(x)
        places = 0 if a >= 100 or a == int(a) else 2 if a >= 1 else 3 if a >= 0.01 else 6
    r = round(x, places)
    if r == int(r):
        s = "{:,}".format(int(r))
    else:
        s = ("{:,.%df}" % places).format(r).rstrip("0").rstrip(".")
    return ("minus " + s[1:]) if s.startswith("-") else s


# ---------------------------------------------------------------- units
# (aliases, kind, size in the kind's base unit: ml, g, m, or a temperature scale)
UNITS = [
    (("millilitre", "milliliter", "ml", "mls"), "volume", 1.0),
    (("centilitre", "centiliter", "cl"), "volume", 10.0),
    (("decilitre", "deciliter", "dl"), "volume", 100.0),
    (("litre", "liter", "l"), "volume", 1000.0),
    (("cup",), "volume", 236.5882365),
    (("tablespoon", "tbsp", "tbs"), "volume", 14.78676478),
    (("teaspoon", "tsp"), "volume", 4.928921594),
    (("fluid ounce", "fl oz", "fl. oz"), "volume", 29.57352956),
    (("pint",), "volume", 473.176473),
    (("quart",), "volume", 946.352946),
    (("gallon",), "volume", 3785.411784),
    (("milligram", "mg"), "weight", 0.001),
    (("gram", "gramme", "g"), "weight", 1.0),
    (("kilogram", "kilogramme", "kilo", "kg"), "weight", 1000.0),
    (("ounce", "oz"), "weight", 28.349523125),
    (("pound", "lb", "lbs"), "weight", 453.59237),
    (("stone",), "weight", 6350.29318),
    (("millimetre", "millimeter", "mm"), "length", 0.001),
    (("centimetre", "centimeter", "cm"), "length", 0.01),
    (("metre", "meter", "m"), "length", 1.0),
    (("kilometre", "kilometer", "km", "k"), "length", 1000.0),
    (("inch", "in"), "length", 0.0254),
    (("foot", "feet", "ft"), "length", 0.3048),
    (("yard", "yd"), "length", 0.9144),
    (("mile", "mi"), "length", 1609.344),
    (("degree celsius", "degrees celsius", "degree centigrade", "degrees centigrade", "celsius", "centigrade",
      "degrees c", "degree c", "c"), "temp", "c"),
    (("degree fahrenheit", "degrees fahrenheit", "fahrenheit", "degrees f", "degree f", "f"), "temp", "f"),
    (("kelvin", "kelvins"), "temp", "k"),
]
_SAY = {"volume": {1.0: "millilitre", 10.0: "centilitre", 100.0: "decilitre", 1000.0: "litre"},
        "length": {}, "weight": {}}
TEMP_NAME = {"c": "degrees Celsius", "f": "degrees Fahrenheit", "k": "kelvin"}


def _plural(word):
    if word in ("feet", "celsius", "fahrenheit", "centigrade", "kelvin") or word.endswith("s") and len(word) > 3:
        return word
    if word.endswith("inch"):
        return word + "es"
    if word == "foot":
        return "feet"
    if word == "stone":
        return "stone"
    return word + "s"


def _unit(phrase):
    """'cups' -> (name, kind, size); 'degrees fahrenheit' -> ...; None if not a unit."""
    p = re.sub(r"\s+", " ", phrase.strip().strip(".")).rstrip("s") if phrase.strip() not in ("lbs", "mls", "degrees c", "degrees f") else phrase.strip()
    p_full = re.sub(r"\s+", " ", phrase.strip().strip("."))
    p_full = re.sub(r"^(?:us|u s|american|metric)\s+", "", p_full)
    p = re.sub(r"^(?:us|u s|american|metric)\s+", "", p)
    for aliases, kind, size in UNITS:
        for a in aliases:
            if p_full == a or p == a or p_full == a + "s" or p_full == a + "es" or (a == "foot" and p_full == "feet"):
                return aliases[0], kind, size
    return None


_NUMRE = r"(\d+(?:\.\d+)?|a half|half an?|half|a quarter|quarter|an?|one)"


def _amount(s):
    s = s.strip()
    return {"a half": 0.5, "half": 0.5, "half a": 0.5, "half an": 0.5, "a quarter": 0.25, "quarter": 0.25,
            "a": 1.0, "an": 1.0, "one": 1.0}.get(s, None) if not re.match(r"\d", s) else float(s)


def _conversion(t):
    """(amount, from-phrase, to-phrase) for 'convert 4 cups to millilitres', 'what's 350 f in celsius',
    'how many grams in 2 ounces', 'how many teaspoons are in a tablespoon'."""
    s = re.sub(r"^(?:(?:hey|ok|okay|so|please)\s+)*(?:(?:can|could|would|will) you\s+)?(?:tell me\s+)?", "", t)
    m = re.match(r"^how many ([a-z][a-z .]*?) (?:(?:are |is )?(?:there )?(?:in|to|make up|go into)|is|are|makes?|equals?) "
                 r"(?:an? |one )?"
                 r"(?:(\d+(?:\.\d+)?|a half|half an?|half|a quarter|quarter) )?([a-z][a-z .]*)$", s)
    if m:
        amt = _amount(m.group(2)) if m.group(2) else 1.0
        return amt, m.group(3), m.group(1)
    s = re.sub(r"^(?:what(?:'s| is| are)?|whats|how much (?:is|are)?|convert|change|turn)\s+", "", s)
    m = re.match(r"^%s\s+(?:of\s+)?([a-z°][a-z .°]*?)\s+(?:to|in|into|as|in terms of)\s+([a-z°][a-z .°]*)$" % _NUMRE, s)
    if m:
        amt = _amount(m.group(1))
        if amt is None:
            return None
        return amt, m.group(2), m.group(3)
    return None


def _units(t):
    c = _conversion(t)
    if not c:
        return None
    amt, a, b = c
    ua, ub = _unit(a), _unit(b)
    if not ua or not ub:
        return None
    if ua[1] != ub[1]:
        return {"kind": "units", "amount": amt, "from": ua[0], "to": ub[0], "mismatch": True,
                "from_kind": ua[1], "to_kind": ub[1]}
    return {"kind": "units", "amount": amt, "from": ua[0], "to": ub[0]}


def _lookup(name):
    for aliases, kind, size in UNITS:
        if aliases[0] == name:
            return kind, size
    raise KeyError(name)


def _temp(x, a, b):
    c = {"c": x, "f": (x - 32) * 5 / 9, "k": x - 273.15}[a]
    return {"c": c, "f": c * 9 / 5 + 32, "k": c + 273.15}[b]


def _name(unit, n, kind):
    if kind == "temp":
        return TEMP_NAME[_lookup(unit)[1]]
    word = unit
    return word if abs(n - 1) < 1e-9 else _plural(word)


def units_answer(it):
    amt = it["amount"]
    if it.get("mismatch"):
        if {it["from_kind"], it["to_kind"]} == {"volume", "weight"}:
            return "Cups to grams depends on what's in the cup. I can convert volume to volume, " \
                   "or weight to weight."
        return "I can't turn %s into %s." % (_plural(it["from"]), _plural(it["to"]))
    kind, a = _lookup(it["from"])
    _k, b = _lookup(it["to"])
    if kind == "temp":
        v = _temp(amt, a, b)
        return "%s %s is %s %s." % (say_number(amt), TEMP_NAME[a], say_number(v, 0 if abs(v) >= 10 else 1), TEMP_NAME[b])
    v = amt * a / b
    shown = say_number(v)
    lead = {0.5: "Half a %s", 0.25: "A quarter %s", 0.75: "Three quarters of a %s"}.get(amt)
    if lead:
        lead = lead % it["from"]
    else:
        lead = "%s %s" % (say_number(amt), _name(it["from"], amt, kind))
    exact = abs(round(v, 6) - float(shown.replace(",", "").replace("minus ", "-"))) < 1e-9
    return "%s is %s%s %s." % (lead, "" if exact else "about ", shown, _name(it["to"], v, kind))


# ---------------------------------------------------------------- money
CURRENCIES = [
    ("USD", ("us dollar", "u s dollar", "american dollar", "united states dollar", "dollar", "buck", "usd")),
    ("CAD", ("canadian dollar", "cad")), ("AUD", ("australian dollar", "aussie dollar", "aud")),
    ("NZD", ("new zealand dollar", "nzd")), ("HKD", ("hong kong dollar", "hkd")),
    ("SGD", ("singapore dollar", "sgd")),
    ("EUR", ("euro", "eur")), ("GBP", ("british pound", "pound sterling", "pounds sterling", "sterling",
                                         "uk pound", "english pound", "pound", "quid", "gbp")),
    ("JPY", ("japanese yen", "yen", "jpy")), ("CHF", ("swiss franc", "franc", "chf")),
    ("CNY", ("chinese yuan", "yuan", "renminbi", "cny")), ("INR", ("indian rupee", "rupee", "inr")),
    ("MXN", ("mexican peso", "peso", "mxn")), ("BRL", ("brazilian real", "real", "reais", "brl")),
    ("SEK", ("swedish krona", "swedish kronor", "sek")), ("NOK", ("norwegian krone", "norwegian kroner", "nok")),
    ("DKK", ("danish krone", "danish kroner", "dkk")), ("PLN", ("polish zloty", "zloty", "pln")),
    ("CZK", ("czech koruna", "czech crown", "czk")), ("HUF", ("hungarian forint", "forint", "huf")),
    ("TRY", ("turkish lira", "lira", "try")), ("ZAR", ("south african rand", "rand", "zar")),
    ("KRW", ("south korean won", "korean won", "won", "krw")), ("THB", ("thai baht", "baht", "thb")),
    ("ILS", ("israeli shekel", "shekel", "ils")), ("ISK", ("icelandic krona", "isk")),
    ("RON", ("romanian leu", "leu", "ron")), ("PHP", ("philippine peso", "php")),
    ("IDR", ("indonesian rupiah", "rupiah", "idr")), ("MYR", ("malaysian ringgit", "ringgit", "myr")),
]
NAMES = {"USD": ("US dollar", "US dollars"), "EUR": ("euro", "euros"), "GBP": ("British pound", "British pounds"),
         "JPY": ("Japanese yen", "Japanese yen"), "CAD": ("Canadian dollar", "Canadian dollars"),
         "AUD": ("Australian dollar", "Australian dollars"), "NZD": ("New Zealand dollar", "New Zealand dollars"),
         "HKD": ("Hong Kong dollar", "Hong Kong dollars"), "SGD": ("Singapore dollar", "Singapore dollars"),
         "CHF": ("Swiss franc", "Swiss francs"), "CNY": ("Chinese yuan", "Chinese yuan"),
         "INR": ("Indian rupee", "Indian rupees"), "MXN": ("Mexican peso", "Mexican pesos"),
         "BRL": ("Brazilian real", "Brazilian reais"), "SEK": ("Swedish krona", "Swedish kronor"),
         "NOK": ("Norwegian krone", "Norwegian kroner"), "DKK": ("Danish krone", "Danish kroner"),
         "PLN": ("Polish zloty", "Polish zloty"), "CZK": ("Czech koruna", "Czech korunas"),
         "HUF": ("Hungarian forint", "Hungarian forints"), "TRY": ("Turkish lira", "Turkish lira"),
         "ZAR": ("South African rand", "South African rand"), "KRW": ("South Korean won", "South Korean won"),
         "THB": ("Thai baht", "Thai baht"), "ILS": ("Israeli shekel", "Israeli shekels"),
         "ISK": ("Icelandic krona", "Icelandic kronur"), "RON": ("Romanian leu", "Romanian lei"),
         "PHP": ("Philippine peso", "Philippine pesos"), "IDR": ("Indonesian rupiah", "Indonesian rupiah"),
         "MYR": ("Malaysian ringgit", "Malaysian ringgit")}


def _currency(phrase):
    p = re.sub(r"\s+", " ", phrase.strip().strip("."))
    p = re.sub(r"^(?:the|a|an|one)\s+", "", p)
    for code, names in CURRENCIES:
        for n in names:
            if p in (n, n + "s", n + "es"):
                return code
    return None


def _money(t):
    c = _conversion(t)
    if not c:
        m = re.match(r"^(?:what(?:'s| is)?|whats|how much is) (?:the )?(?:exchange rate|rate) (?:for|from|between|of) "
                     r"(?:the )?([a-z ]+?) (?:to|and|in|into) (?:the )?([a-z ]+)$", t)
        if not m:
            return None
        c = (1.0, m.group(1), m.group(2))
    amt, a, b = c
    ca, cb = _currency(a), _currency(b)
    if not ca or not cb:
        return None
    return {"kind": "money", "amount": amt, "from": ca, "to": cb}


_cache = {}
_lock = threading.Lock()


def rate(a, b):
    """(rate, date) for one a in b, from the ECB's latest rates (kept an hour)."""
    with _lock:
        hit = _cache.get((a, b))
        if hit and time.time() - hit[0] < 3600:
            return hit[1]
    req = urllib.request.Request(RATES + "base=%s&symbols=%s" % (a, b), headers={"User-Agent": AGENT})
    with urllib.request.urlopen(req, timeout=10) as r:
        got = json.loads(r.read().decode("utf-8"))
    out = (float(got["rates"][b]), got["date"])
    with _lock:
        _cache[(a, b)] = (time.time(), out)
    return out


def _money_name(code, n):
    one, many = NAMES.get(code, (code, code))
    return one if abs(n - 1) < 1e-9 else many


def money_answer(it, now):
    a, b, amt = it["from"], it["to"], it["amount"]
    if a == b:
        return "That's the same currency."
    try:
        r, day = rate(a, b)
    except Exception:       # noqa: BLE001 — offline, or the service is down
        return "I couldn't reach the exchange rate service."
    v = amt * r
    when = dt.date.fromisoformat(day)
    if when == now.date():
        at = "today's rate"
    elif (now.date() - when).days < 7:
        at = "%s's rate" % when.strftime("%A")
    else:
        at = "the rate of %s" % when.strftime("%B %-d")
    places = 0 if v >= 1000 else 2
    return "%s %s is %s %s, at %s." % (say_number(amt), _money_name(a, amt), say_number(v, places),
                                       _money_name(b, v), at)


# ---------------------------------------------------------------- together
def parse(text):
    t = _tidy(text)
    if not t:
        return None
    m = _money(t)
    if m:
        return m
    u = _units(t)
    if u:
        return u
    toks = _sum(t)
    if toks:
        return {"kind": "math", "tokens": toks}
    return None


OP_WORDS = {"+": "plus", "-": "minus", "*": "times", "/": "divided by", "^": "to the power of"}


def _heard_number(tok):
    """A number as it was heard: '1007' -> '1,007', '2.5' stays; never rounded."""
    if re.fullmatch(r"\d+", tok):
        return "{:,}".format(int(tok))
    return tok


def say_sum(toks):
    """The sum back in words, as it was heard: ['16', '*', '1007'] -> '16 times 1,007';
    '( 15 / 100 ) * 80' -> '15 percent of 80'; 'sqrt 144' -> 'the square root of 144';
    'x ^ 2' -> 'x squared'. Brackets are said as 'open bracket' and 'close bracket'."""
    out, i, n = [], 0, len(toks)
    while i < n:
        t = toks[i]
        if t == "(" and i + 5 < n and toks[i + 2:i + 6] == ["/", "100", ")", "*"]:
            out += [_heard_number(toks[i + 1]), "percent of"]
            i += 6
            continue
        if t == "^" and i + 1 < n and toks[i + 1] in ("2", "3") and (i + 2 >= n or toks[i + 2] != "^"):
            out.append("squared" if toks[i + 1] == "2" else "cubed")
            i += 2
            continue
        if t == "sqrt":
            out.append("the square root of")
        elif t == "(":
            out.append("open bracket")
        elif t == ")":
            out.append("close bracket")
        elif t in OP_WORDS:
            out.append(OP_WORDS[t])
        else:
            out.append(_heard_number(t))
        i += 1
    return " ".join(out)


def math_answer(it):
    try:
        v = evaluate(it["tokens"])
    except ZeroDivisionError:
        return "%s: you can't divide by zero." % (lambda x: x[0].upper() + x[1:])(say_sum(it["tokens"]))
    except (OverflowError, RecursionError):
        return "That number is too big for me."
    except ValueError:
        return "Sorry, I couldn't work that sum out."
    said = say_sum(it["tokens"])
    said = said[0].upper() + said[1:]
    return "%s is %s." % (said, say_number(v, None if abs(v) >= 1 or v == 0 else 6))


def answer(it, now):
    k = it["kind"]
    if k == "math":
        return math_answer(it)
    if k == "units":
        return units_answer(it)
    return money_answer(it, now)
