"""The assistant's replies and its clock, on a pretend clock, with a silent speaker.
Run: python3 tests/test_brain.py"""
import datetime as dt
import os
import sys
import tempfile
import time

T = tempfile.mkdtemp(prefix="asst-brain-")
os.environ["BPSS_ASSISTANT_CONFIG"] = os.path.join(T, "cfg")
os.environ["BPSS_ASSISTANT_DATA"] = os.path.join(T, "data")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from bpss_assistant import brain, store  # noqa: E402

clock = [dt.datetime(2026, 12, 17, 14, 30)]
said = []


class Mute:
    def chime(self, w): said.append("<%s>" % w)
    def say(self, t): said.append(t)
    def stop(self): pass
    def ready(self): pass


settings = store.Settings()
settings.update(name="solara")
items = store.Items()
alerts = []
b = brain.Brain(settings, items, Mute(), on_alert=lambda a, on: alerts.append((a.text, on)), now=lambda: clock[0])
fails = count = 0


def check(cond, what, got=None):
    global fails, count
    count += 1
    if not cond:
        fails += 1
        print("FAIL", what, "" if got is None else repr(got))


def ask(text):
    return b.handle(text)


def advance(seconds):
    clock[0] += dt.timedelta(seconds=seconds)
    b.tick()
    for _ in range(50):
        if b.alert is None:
            break
        time.sleep(0.01)


r, f = ask("Solara, set a timer for 10 minutes called pasta")
check(r == "Pasta timer, 10 minutes, starting now." and not f, "timer reply", r)
r, f = ask("set a timer")
check(r == "For how long?" and f, "asks how long", r)
r, f = ask("5 minutes")
check(r == "5 minutes, starting now.", "takes the follow-up", r)
r, _ = ask("how long is left on the pasta timer")
check(r == "10 minutes left on the pasta timer.", "time left", r)
r, _ = ask("cancel the timer")
check(r.startswith("Which one?"), "asks which of two", r)
r, _ = ask("cancel the 5 minute timer")
check(r == "The 5 minutes timer cancelled.", "cancels by length", r)

# the pasta timer goes off
advance(599)
check(b.alert is None, "not yet")
advance(2)
check(b.alert is not None and b.alert.text == "Your pasta timer is done.", "timer goes off", alerts)
r, _ = ask("stop")
check(b.alert is None and not items.of("timer"), "stop ends it and it's gone")

# reminders
r, _ = ask("remind me in 20 minutes to check the oven")
check(r == "OK, I'll remind you in 20 minutes to check the oven.", "remind in", r)
r, _ = ask("remind me at 7 pm to take the bins out")
check(r == "OK, I'll remind you at 7 pm to take the bins out.", "remind at", r)
r, _ = ask("remind me to call mum tomorrow at 9 am")
check(r == "OK, I'll remind you tomorrow at 9 am to call mum.", "remind tomorrow", r)
r, f = ask("remind me to water the plants")
check(r == "When should I remind you?" and f, "asks when", r)
r, _ = ask("at 6 pm")
check(r == "OK, I'll remind you at 6 pm to water the plants.", "takes when", r)
r, _ = ask("remind me every 45 minutes to drink water until 5 pm")
check(r == "OK, every 45 minutes, until 5 pm, I'll remind you to drink water.", "interval", r)
r, _ = ask("every tuesday at 7 pm remind me to put the bins out")
check(r == "OK. Tuesdays at 7 pm, I'll remind you to put the bins out.", "schedule", r)

advance(20 * 60)
check(b.alert is not None and b.alert.text == "Reminder: check the oven.", "reminder goes off", b.alert and b.alert.text)
r, _ = ask("snooze")
check(r == "Snoozed for 9 minutes." and b.alert is None, "snooze", r)
advance(9 * 60)
check(b.alert is not None and "check the oven" in b.alert.text, "snoozed one comes back", b.alert and b.alert.text)
b.stop_alert()

# interval: set at 14:40:01, so first at 15:25:01, then every 45 minutes; after 17:00 it's gone
ev = items.of("every")[0]
first = dt.datetime(2026, 12, 17, 15, 25, 1)
check(dt.datetime.fromtimestamp(ev["due"]) == first, "first interval", dt.datetime.fromtimestamp(ev["due"]))
clock[0] = first
advance(0)
check(b.alert is not None and b.alert.text == "Reminder: drink water.", "interval goes off", b.alert and b.alert.text)
b.stop_alert()
check(dt.datetime.fromtimestamp(items.of("every")[0]["due"]) == first + dt.timedelta(minutes=45), "next round")
clock[0] = dt.datetime(2026, 12, 17, 17, 30)
advance(0)
check(not items.of("every"), "interval ends after its until time", items.of("every"))

# schedule moves to next Tuesday after it goes off
sc = items.of("schedule")[0]
check(dt.datetime.fromtimestamp(sc["due"]) == dt.datetime(2026, 12, 22, 19, 0), "next Tuesday 7 pm")
b.stop_alert()
clock[0] = dt.datetime(2026, 12, 22, 19, 0)
for _ in range(6):          # the other reminders that came due on the way go off first
    advance(0)
    b.stop_alert()
check(dt.datetime.fromtimestamp(items.of("schedule")[0]["due"]) == dt.datetime(2026, 12, 29, 19, 0), "then the week after",
      dt.datetime.fromtimestamp(items.of("schedule")[0]["due"]))

# lists and cancelling
r, _ = ask("what are my reminders")
check("Tuesdays at 7 pm: put the bins out." in r, "lists the schedule", r)
r, _ = ask("cancel the reminder about the bins")
check(r == "Cancelled the reminder to put the bins out." and not items.of("schedule"), "cancel by words", r)
r, _ = ask("what time is it")
check(r.startswith("It's "), "time", r)
r, _ = ask("sing me a song about cheese")
check(r.startswith("Sorry, I can't help with that yet."), "understood but can't", r)
r, _ = ask("hmm")
check(r == "Sorry, I didn't catch that.", "unclear", r)

# from the live test: cancelling by time
ask("remind me at 5 pm to feed the dogs")
ask("remind me at 5 pm to have dinner")
r, _ = ask("cancel my 5 pm reminder")
check(r == "At 5 pm you have feed the dogs and have dinner. Which one, or both?", "asks which at 5 pm", r)
r, _ = ask("Cancel my 5 pm reminder to feed the dogs.")
check(r == "Cancelled your 5 pm reminder to feed the dogs.", "one by time and words", r)
ask("remind me at 5 pm to feed the dogs")
r, _ = ask("Cancel both of my 5pm reminders.")
check(r in ("Cancelled your 2 reminders at 5 pm: feed the dogs and have dinner.",
           "Cancelled your 2 reminders at 5 pm: have dinner and feed the dogs.") and
      not [i for i in items.of("remind") if dt.datetime.fromtimestamp(i["due"]).hour == 17], "both at 5 pm", r)
ask("remind me at 9 pm to lock up")
r, _ = ask("cancel my 6 am alarm")
check(r == "You don't have a reminder at 6 am." and len(items.of("remind")) == 1, "none at that time, the rest kept", r)
r, f = ask("Cancel.")
check(r == "" and not f, "a bare cancel closes quietly", r)

# weather, from a fixed forecast: the asked day's temperatures and rain only
from bpss_assistant import weather  # noqa: E402
_hours = ["2026-12-%02dT%02d:00" % (d, h) for d in (17, 18, 19, 20) for h in range(24)]
_temp = [7.0 + (h % 24) / 10 for h in range(96)]
_prob = [0] * 96
_mm = [0.0] * 96
_prob[21], _mm[21], _temp[21] = 60, 0.4, 8.6            # today 9 pm
_prob[24 + 8], _mm[24 + 8], _temp[24 + 8] = 10, 0.0, -0.6   # tomorrow 8 am
weather.forecast = lambda lat, lon: {"daily": {
    "time": ["2026-12-17", "2026-12-18", "2026-12-19", "2026-12-20"],
    "temperature_2m_min": [6.7, 8.3, -2.4, 4.6], "temperature_2m_max": [9.3, 10.3, 0.6, 4.9],
    "precipitation_probability_max": [100, 35, 5, 60], "precipitation_sum": [2.7, 0.4, 0.0, 1.0]},
    "hourly": {"time": _hours, "temperature_2m": _temp, "precipitation_probability": _prob, "precipitation": _mm}}
clock[0] = dt.datetime(2026, 12, 17, 9, 0)
r, _ = ask("what's the weather today")
check(r == "Set your town in Settings first, under Weather.", "asks for a town first", r)
settings["weather_place"] = {"name": "Bergen, Vestland, Norway", "short": "Bergen", "lat": 60.39, "lon": 5.32}
r, _ = ask("what's the weather today")
check(r == "Today in Bergen: 7 to 9 degrees, with a 100 percent chance of rain, about 3 millimetres.", "today", r)
r, _ = ask("will it rain tomorrow")
check(r == "Tomorrow in Bergen: 8 to 10 degrees, with a 35 percent chance of rain, about 0.4 millimetres.", "tomorrow", r)
r, _ = ask("how cold is it on Saturday")
check(r == "On Saturday in Bergen: minus 2 to 1 degree, and it should stay dry.", "Saturday, below zero", r)
r, _ = ask("what's the weather on Sunday")
check(r == "On Sunday in Bergen: around 5 degrees, with a 60 percent chance of rain, about 1 millimetre.", "one temperature", r)
r, _ = ask("Will it rain? Will it rain at 9 pm?")
check(r == "At 9 pm today in Bergen: 9 degrees, with a 60 percent chance of rain, about 0.4 millimetres.", "at an hour", r)
r, _ = ask("will it rain at 9")
check(r.startswith("At 9 pm today"), "'at 9' in the morning means 9 pm", r)
r, _ = ask("what's the weather tomorrow at 8 am")
check(r == "At 8 am tomorrow in Bergen: minus 1 degree, and it should stay dry.", "tomorrow at an hour", r)
r, _ = ask("will it rain next Thursday")
check(r == "I don't have a forecast for that day.", "past the forecast", r)

# spelling
r, _ = ask("How do you spell serendipitous?")
check(r == "Serendipitous is spelled S, E, R, E, N, D, I, P, I, T, O, U, S.", "spell", r)
r, _ = ask("How do I spell New York?")
check(r == "New York is spelled N, E, W, space, Y, O, R, K.", "two words, capitals kept", r)
r, _ = ask("spell it")
check(r.startswith("Which word?"), "which word", r)
from bpss_assistant import speech  # noqa: E402
r = speech.spoken_letters("Rhythm is spelled R, H, Y, T, H, M.")
check(r == "Rhythm is spelled. ar. aitch. why. tee. aitch. em.", "letters said by name", r)
r = speech.spoken_numbers("16,119 yen, 23.48 pounds, 7 cups at 4:43 pm")
check(r == "sixteen thousand one hundred nineteen yen, 23 point 4 8 pounds, 7 cups at 4:43 pm", "numbers said whole", r)
r = speech.spoken_letters("I think I can. It's 7 pm, OK?")
check(r == "I think I can. It's 7 pm, OK?", "ordinary sentences untouched", r)

# sums, units, money (a fixed rate: the real one changes daily)
from bpss_assistant import calc  # noqa: E402
for q, want in (("What is 16 minus 8?", "16 minus 8 is 8."), ("What's 7 times 6?", "7 times 6 is 42."),
                ("12 divided by 5", "12 divided by 5 is 2.4."), ("What is 15% of 80?", "15 percent of 80 is 12."),
                ("square root of 81", "The square root of 81 is 9."), ("2 to the power of 10", "2 to the power of 10 is 1,024."),
                ("What's 10 divided by 0?", "10 divided by 0: you can't divide by zero."), ("100 / 7", "100 divided by 7 is 14.29."),
                ("Convert 4 cups to milliliters.", "4 cups is about 946 millilitres."),
                ("What is 350 degrees Fahrenheit in Celsius?", "350 degrees Fahrenheit is 177 degrees Celsius."),
                ("How many teaspoons are in a tablespoon?", "1 tablespoon is 3 teaspoons."),
                ("convert a half cup to tablespoons", "Half a cup is 8 tablespoons."),
                ("What's 70 kg in pounds?", "70 kilograms is about 154 pounds."),
                ("convert 2 cups to grams", "Cups to grams depends on what's in the cup. I can convert volume to volume, or weight to weight.")):
    r, _ = ask(q)
    check(r == want, q, r)
calc.rate = lambda a, b: ({("USD", "GBP"): 0.78282, ("EUR", "USD"): 1.0711}[(a, b)], clock[0].strftime("%Y-%m-%d"))
r, _ = ask("Convert $30 to British pounds.")
check(r == "30 US dollars is 23.48 British pounds, at today's rate.", "money", r)
r, _ = ask("Convert 30 euros to US dollars.")
check(r == "30 euros is 32.13 US dollars, at today's rate.", "money back", r)
def _down(a, b):
    raise OSError("offline")
calc.rate = _down
r, _ = ask("Convert 30 euros to US dollars.")
check(r == "I couldn't reach the exchange rate service.", "offline", r)

# survives a restart
items.add("remind", "kept", (clock[0] + dt.timedelta(hours=1)).timestamp())
check(any(i.get("label") == "kept" for i in store.Items().items), "saved to disk")

print("%d checks, %d failed" % (count, fails))
sys.exit(1 if fails else 0)
