"""The weather for one day: its temperatures and its rain, from Open-Meteo (free, no account), for the
town set in Settings. Nothing is looked up until a town is set; the town is found by name with
Open-Meteo's own place search, and only its coordinates (rounded to about a kilometre) are sent for
the forecast. Forecasts are kept for 30 minutes."""
import datetime as dt
import json
import threading
import time
import urllib.parse
import urllib.request

GEO = "https://geocoding-api.open-meteo.com/v1/search?"
FORECAST = "https://api.open-meteo.com/v1/forecast?"
DAYS_AHEAD = 16
AGENT = "BPSS-Assistant"

_cache = {}
_lock = threading.Lock()


def _get(url, timeout=10):
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def find_places(name, count=6):
    """Towns matching a name: [{'name': 'Bergen, Vestland, Norway', 'lat': .., 'lon': ..}]."""
    q = urllib.parse.urlencode({"name": name.strip(), "count": count, "language": "en", "format": "json"})
    out = []
    for p in _get(GEO + q).get("results") or []:
        label = ", ".join(x for x in (p.get("name"), p.get("admin1"), p.get("country")) if x)
        out.append({"name": label, "short": p.get("name") or label,
                    "lat": round(float(p["latitude"]), 2), "lon": round(float(p["longitude"]), 2)})
    return out


def forecast(lat, lon):
    """Open-Meteo's forecast: {'daily': {'time': [...], 'temperature_2m_max': [...], ...},
    'hourly': {'time': ['2026-12-17T21:00', ...], 'temperature_2m': [...], ...}}."""
    key = (round(lat, 2), round(lon, 2))
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < 1800:
            return hit[1]
    q = urllib.parse.urlencode({
        "latitude": key[0], "longitude": key[1], "timezone": "auto", "forecast_days": DAYS_AHEAD,
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,precipitation_sum",
        "hourly": "temperature_2m,precipitation_probability,precipitation"})
    got = _get(FORECAST + q)
    out = {"daily": got["daily"], "hourly": got.get("hourly") or {}}
    with _lock:
        _cache[key] = (time.time(), out)
    return out


def _deg(x):
    n = int(round(x))
    return "%d degree%s" % (n, "" if abs(n) == 1 else "s") if n >= 0 else "minus %d degree%s" % (-n, "" if n == -1 else "s")


def _rain(prob, mm):
    if prob is None:
        prob = 100 if (mm or 0) >= 0.5 else 0
    if prob < 15 and (mm or 0) < 0.2:
        return "and it should stay dry"
    amount = ""
    if mm is not None and mm >= 0.05:
        amount = ", about %s millimetre%s" % (("%.0f" % mm) if mm >= 2 else ("%.1f" % mm).rstrip("0").rstrip("."),
                                               "" if abs(mm - 1) < 0.05 else "s")
    return "with a %d percent chance of rain%s" % (prob, amount)


def say_day(day, now):
    if day == 0:
        return "Today"
    if day == 1:
        return "Tomorrow"
    when = now + dt.timedelta(days=day)
    return ("On " + when.strftime("%A")) if day < 7 else ("On " + when.strftime("%A the ") + _nth(when.day))


def _nth(n):
    return "%d%s" % (n, "th" if 11 <= n % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th"))


def _hour(h):
    return "midnight" if h == 0 else "noon" if h == 12 else "%d %s" % (h % 12 or 12, "am" if h < 12 else "pm")


def report(place, day, now, hour=None):
    """What to say about the temperature and the rain on one day (0 = today) at the place; with an
    hour (0-23), about that hour of that day."""
    if not place:
        return "Set your town in Settings first, under Weather."
    if day < 0:
        return "I can only tell you about today and the days ahead."
    if day >= DAYS_AHEAD:
        return "I can only see %d days ahead." % DAYS_AHEAD
    try:
        f = forecast(place["lat"], place["lon"])
    except Exception:       # noqa: BLE001 — offline, or the service is down
        return "I couldn't reach the weather service."
    d = f["daily"]
    want = (now + dt.timedelta(days=day)).strftime("%Y-%m-%d")
    town = place.get("short") or place["name"]
    if hour is not None:
        h = f.get("hourly") or {}
        stamp = "%sT%02d:00" % (want, hour)
        if stamp not in (h.get("time") or []):
            return "I don't have a forecast for that hour."
        i = h["time"].index(stamp)
        if day == 0:
            when = "At %s today" % _hour(hour)
        elif day == 1:
            when = "At %s tomorrow" % _hour(hour)
        else:
            when = "%s at %s" % (say_day(day, now), _hour(hour))
        return "%s in %s: %s, %s." % (when, town, _deg(h["temperature_2m"][i]),
                                      _rain(h["precipitation_probability"][i], h["precipitation"][i]))
    if want not in d["time"]:
        return "I don't have a forecast for that day."
    i = d["time"].index(want)
    lo, hi = d["temperature_2m_min"][i], d["temperature_2m_max"][i]
    prob, mm = d["precipitation_probability_max"][i], d["precipitation_sum"][i]
    temps = ("around %s" % _deg(hi)) if int(round(lo)) == int(round(hi)) else \
        "%s to %s" % (_deg(lo).replace(" degrees", "").replace(" degree", ""), _deg(hi))
    return "%s in %s: %s, %s." % (say_day(day, now), town, temps, _rain(prob, mm))
