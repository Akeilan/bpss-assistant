"""What each spoken request means, as Whisper writes it down. Run: python3 tests/test_intents.py"""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from bpss_assistant import intents, words  # noqa: E402

NOW = dt.datetime(2026, 12, 17, 14, 30)      # a Thursday afternoon
fails = 0
count = 0


def check(said, **want):
    global fails, count
    count += 1
    got = intents.parse(said, NOW, name="solara")
    bad = {k: (got.get(k), v) for k, v in want.items() if got.get(k) != v}
    if bad:
        fails += 1
        print("FAIL %r\n     got %r\n     want %r" % (said, {k: got.get(k) for k in want}, want))


def at(day_offset, h, m=0):
    return (NOW + dt.timedelta(days=day_offset)).replace(hour=h, minute=m, second=0, microsecond=0)


# timers
check("Solara, set a timer for 10 minutes.", kind="timer", seconds=600, label=None)
check("Set a timer for ten minutes called pasta.", kind="timer", seconds=600, label="pasta")
check("Set a pasta timer for 12 minutes", kind="timer", seconds=720, label="pasta")
check("Start a timer for an hour and a half.", kind="timer", seconds=5400)
check("Timer for 90 seconds.", kind="timer", seconds=90)
check("Set a 5 minute timer for the eggs.", kind="timer", seconds=300, label="eggs")
check("Set a timer for 1 hour and 15 minutes.", kind="timer", seconds=4500)
check("Set a timer for half an hour", kind="timer", seconds=1800)
check("Set a timer for twenty five minutes for the bread", kind="timer", seconds=1500, label="bread")
check("Set a timer.", kind="timer", seconds=None)
check("Cancel the pasta timer.", kind="timer_cancel", label="pasta", all=False)
check("Cancel the timer.", kind="timer_cancel", label=None, all=False)
check("Cancel all timers.", kind="timer_cancel", all=True)
check("Cancel the 10 minute timer.", kind="timer_cancel", seconds=600)
check("How long is left on the pasta timer?", kind="timer_left", label="pasta")
check("How much time is left?", kind="timer_left", label=None)
check("What timers do I have?", kind="list", what="timers")

# reminders at a time
check("Remind me at 7 p.m. to take the bins out.", kind="remind", text="take the bins out", when=at(0, 19))
check("Remind me to take the bins out at 7 PM.", kind="remind", text="take the bins out", when=at(0, 19))
check("Remind me in 20 minutes to check the oven.", kind="remind", text="check the oven",
      when=NOW + dt.timedelta(minutes=20))
check("Remind me to call mum tomorrow at 9 a.m.", kind="remind", text="call mum", when=at(1, 9))
check("Remind me on Tuesday at 6:30 pm to pay the rent.", kind="remind", text="pay the rent", when=at(5, 18, 30))
check("Remind me at 8 to feed the cat.", kind="remind", text="feed the cat", when=at(0, 20))
check("Remind me at half past seven to ring Dave.", kind="remind", text="ring dave", when=at(0, 19, 30))
check("Set a reminder for noon tomorrow to water the plants.", kind="remind", text="water the plants", when=at(1, 12))
check("Remind me about the dentist in 2 hours", kind="remind", text="dentist", when=NOW + dt.timedelta(hours=2))
check("Set an alarm for 6:45 am", kind="remind", alarm=True, when=at(1, 6, 45))
check("Wake me up at 7 tomorrow", kind="remind", alarm=True, when=at(1, 7))

# at intervals
check("Remind me every 45 minutes to drink water until 5 p.m.", kind="remind_every", text="drink water",
      every=2700, until=at(0, 17))
check("Remind me to stretch every hour.", kind="remind_every", text="stretch", every=3600, until=None)
check("Remind me every 30 minutes for the next 2 hours to check the stew.", kind="remind_every",
      text="check the stew", every=1800, until=NOW + dt.timedelta(hours=2))
check("Remind me every half hour to stand up", kind="remind_every", every=1800, text="stand up")

# schedules
check("Every Tuesday at 7 p.m., remind me to put the bins out.", kind="schedule", text="put the bins out",
      rule={"days": [1], "time": [19, 0]})
check("Remind me every weekday at 8 am to take my tablets.", kind="schedule", text="take my tablets",
      rule={"days": [0, 1, 2, 3, 4], "time": [8, 0]})
check("Remind me every Monday and Thursday at 6 to go to the gym.", kind="schedule", text="go to the gym",
      rule={"days": [0, 3], "time": [18, 0]})
check("Remind me every day at 9 pm to lock the back door", kind="schedule", text="lock the back door",
      rule={"days": [0, 1, 2, 3, 4, 5, 6], "time": [21, 0]})
check("Remind me on the 1st of every month to pay the rent", kind="schedule", text="pay the rent",
      rule={"monthly": 1, "time": [9, 0]})
check("Remind me on Sundays at 10 am to call grandma", kind="schedule", text="call grandma",
      rule={"days": [6], "time": [10, 0]})

check("What are my reminders?", kind="list", what="reminders")
check("Cancel the reminder about the bins.", kind="reminder_cancel", text="bins")
check("Stop reminding me to drink water.", kind="reminder_cancel", text="drink water")
check("Cancel all reminders", kind="reminder_cancel", all=True)

# music
check("Solara, play Blue Train by John Coltrane.", kind="play", query="blue train by john coltrane")
check("Play some Fleetwood Mac", kind="shuffle", artist="fleetwood mac")
check("Play Bohemian Rhapsody on YouTube Music.", kind="play", query="bohemian rhapsody")
check("Pause the music.", kind="music", action="pause")
check("Next song", kind="music", action="next")

# alerts and the clock
check("Stop.", kind="stop")
check("Snooze.", kind="snooze", seconds=540)
check("Snooze for 5 minutes", kind="snooze", seconds=300)
check("What time is it?", kind="time")
check("What's the date today?", kind="date")
check("Tell me a joke", kind="joke")
check("Tell me a riddle", kind="riddle")
# from the live test: a bare "Play." means resume; a song still needs "play <song>"
check("Play.", kind="music", action="resume")
check("Cancel.", kind="dismiss")
# weather (NOW is a Thursday): only the day matters
check("What is the weather today?", kind="weather", day=0)
check("Solara, will it rain tomorrow?", kind="weather", day=1)
check("what's the forecast for the day after tomorrow", kind="weather", day=2)
check("do I need an umbrella on Saturday", kind="weather", day=2)
check("how cold will it be next Thursday", kind="weather", day=7)
check("what's the temperature", kind="weather", day=0)
check("is it going to rain this weekend", kind="weather", day=2)
check("remind me tomorrow at 8 am to take an umbrella", kind="remind")
check("Will it rain? Will it rain at 9 pm?", kind="weather", day=0, hour=21)
check("what's the weather tomorrow at 8 am", kind="weather", day=1, hour=8)
check("will it rain at half past 5", kind="weather", day=0, hour=18)
check("what's the forecast for saturday at noon", kind="weather", day=2, hour=12)
check("will it rain tomorrow", kind="weather", day=1, hour=None)
# spelling: the word as Whisper wrote it
check("How do you spell serendipitous?", kind="spell", word="serendipitous")
check("Solara, how do you spell necessary?", kind="spell", word="necessary")
check("Spell rhythm.", kind="spell", word="rhythm")
check("Can you spell the word accommodate please?", kind="spell", word="accommodate")
check("How is Massachusetts spelled?", kind="spell", word="massachusetts")
check("What's the spelling of definitely?", kind="spell", word="definitely")
check("How do I spell New York?", kind="spell", word="new york")
check("how do you spell rain", kind="spell", word="rain")
check("Spell it out for me", kind="spell", word=None)
check("Play Spellbound by Siouxsie and the Banshees", kind="play")
# sums, units, money
check("Solara, what is 16 minus 8?", kind="math")
check("What's 15% of 80?", kind="math")
check("Convert 4 cups to milliliters.", kind="units", amount=4.0, **{"from": "cup", "to": "millilitre"})
check("What is 350 degrees Fahrenheit in Celsius?", kind="units", to="degree celsius")
check("Convert $30 to British pounds.", kind="money", amount=30.0, **{"from": "USD", "to": "GBP"})
check("Convert 10 pounds to kilograms", kind="units", **{"from": "pound", "to": "kilogram"})
check("How many euros is 20 dollars?", kind="money", amount=20.0, **{"from": "USD", "to": "EUR"})
check("Set a timer for 10 minutes", kind="timer")
check("remind me in 5 minutes to check the oven", kind="remind")
check("Play 99 Problems", kind="play")
check("Shuffle songs by Zach Bryan.", kind="shuffle", artist="zach bryan")
check("Play some Zach Bryan", kind="shuffle", artist="zach bryan")
check("Play music by the band Pearl Jam", kind="shuffle", artist="pearl jam")
check("Play Pearl Jam on shuffle", kind="shuffle", artist="pearl jam")
check("Play great expectations by Olivia Rodrigo.", kind="play", query="great expectations by olivia rodrigo")
check("Play some music", kind="music", action="resume")
check("Thanks for boys. Stop.", kind="stop")
check("Thank you, Jeeves.", kind="thanks")
check("Thanks for boys.", kind="thanks")
check("Okay. Pause the music.", kind="music", action="pause")
check("Blah blah. Purple monkey.", kind="unknown")
check("never mind", kind="dismiss")
check("Cancel both of my 5pm reminders.", kind="reminder_cancel", text=None, at=[17, 0, True], all=True)
check("Cancel my 5 pm reminder to feed the dogs.", kind="reminder_cancel", text="feed the dogs", at=[17, 0, True], all=False)
check("Solara, play", kind="music", action="resume")
check("continue playing", kind="music", action="resume")
check("Play not moves by Bob Seager.", kind="play", query="not moves by bob seager")

# words
assert words.say_duration(4500) == "1 hour and 15 minutes", words.say_duration(4500)
assert words.say_duration(45) == "45 seconds"
assert words.say_time(at(1, 19), NOW) == "tomorrow at 7 pm"
assert words.say_time(at(0, 19, 30), NOW) == "7:30 pm"

print("%d checks, %d failed" % (count, fails))
sys.exit(1 if fails else 0)
