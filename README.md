# BPSS Assistant

A voice assistant for the Basic Productivity Software Suite. Give it a name, then talk to it:

- **Timers**: “Solara, set a timer for 10 minutes called pasta”, “how long is left on the pasta
  timer?”, “cancel the 5 minute timer”. Several can run at once.
- **Reminders**: “remind me at 7 pm to take the bins out”, “remind me in 20 minutes to check the
  oven”, “remind me every 45 minutes to drink water until 5 pm”, “cancel my 5 pm reminder”.
- **Schedules**: “every Tuesday at 7 pm remind me to put the bins out”, “on weekdays at 8 am…”,
  “on the 1st of each month…”, or New schedule in the window.
- **Alarms**: “wake me up at 6:30”. Say “stop” or “snooze” while it rings, no name needed.
- **Songs**: “play Blue Train by John Coltrane” plays the top match on YouTube Music in the
  assistant's own music frame, and the reply names the song and its artist, so a wrong match is
  heard at once. “Shuffle Zach Bryan”, “play some Pearl Jam” or “play music by …” shuffles an
  artist's songs. “Pause”, “next”, “previous” and “play” control it. When you say its name over
  music, the music pauses, and it listens once the page confirms it has stopped and the chime
  sounds, so the song's lyrics never get into your request.
- **Weather** for the town set in Settings: the temperature and the rain for the day you ask about
  (“will it rain tomorrow?”, “what's the weather on Saturday?”), or for one hour (“will it rain at
  9 pm?”).
- **Spelling**: “how do you spell necessary?” — it shows the word and reads it letter by letter,
  at half the pace the voice would run the letters together. An American voice (Norman, for the
  British voices) reads the letters, as one run; A, E, L and O are given their sounds directly.
- **Sums**: “what's 16 minus 8?”, “15 percent of 80”, “the square root of 81”. The answer repeats
  the sum as it was heard (“16 minus 8 is 8.”), so a misheard figure shows at once.
- **Conversions**: cooking measures, weights, distances and temperatures (“convert 4 cups to
  millilitres”, “350 Fahrenheit in Celsius”), and money at the European Central Bank's daily rate
  (“convert 30 euros to US dollars”).
- “What time is it?”, “what's the date?”, “what are my reminders?”

It listens only for its own name, so two people's assistants with different names can sit side
by side without answering each other. You can teach it how your name sounds if it's a word it
doesn't know. Before it wakes, Whisper checks that the name was really said, so a child squealing
or a dog barking doesn't wake it. Timers and reminders survive restarts; ones missed while the
computer was off are announced when it's back.

It hears the room, not itself: PipeWire's echo canceller (WebRTC's) takes everything this computer
plays (the music, its own voice, a video) out of the microphone before it listens, so its name sung
in a song doesn't wake it. A TV or another speaker that isn't played through this computer stays
in. Without PipeWire's echo-cancel module (a Kodi box on plain ALSA) it reads the mic as it is.

A card in the top-left corner of the main screen shows what it's doing, the timers, the next
reminders, the song and the last answer. Its tray icon (and a right-click on the card) opens the
menu: show or hide the card, the music frame, mute, a new schedule, the window, Settings.

Voices: Linda and Norman (American English), Northern, Arthur and Albert (British English).

Everything you say is understood on this computer: Vosk listens for the name, Whisper base.en
understands the request, and a Piper voice answers. Audio stays in memory for a few seconds and is
never written down or sent anywhere. Only song searches, the weather for your town and exchange
rates go online.

## Running from the source

    third_party/   # not in git: the Python libraries (venv) and models, see build-deb.sh
    cd app && python3 -m bpss_assistant              # the window
    cd app && python3 -m bpss_assistant --background # listening only, as at login

Set `BPSS_ASSISTANT_DEBUG=1` to log what it hears and says on the console.

## Tests

    python3 tests/test_intents.py     # phrasings → requests
    python3 tests/test_brain.py       # replies, the clock, intervals, schedules, weather, sums
    cd app && python3 ../tests/test_hearing.py        # the listener, fed the assistant's own voice
    cd app && python3 ../tests/test_namecheck.py      # names wake it; squeals, barks, noise don't
    cd app && python3 ../tests/test_roundtrip.py      # spoken request → timer → alert → "stop"
    cd app && python3 ../tests/test_speech_locale.py  # the voice under a decimal-comma locale
    python3 tests/test_music_tail.py                  # the song before the pause stays out of a request
    cd app && python3 ../tests/test_spelling_pace.py  # spelled letters take about twice as long
    python3 tests/test_card_screen.py                 # the card stays on the main screen after a wake
    python3 tests/test_kodi.py                        # music through a stand-in Kodi
    python3 tests/test_relay.py                       # messages to another Assistant: found, offline, cut
    python3 tests/test_people.py                      # messages for people and places, "Telecosa"
    python3 tests/test_held.py                        # message audio wiped 15 s after use (takes 16 s)
    tests/ui_shots.sh OUTDIR                          # screenshots on the test display :7
    DISPLAY=:7 python3 tests/ui_card.py OUTDIR        # the card, the tray menu, the music frame
    DISPLAY=:7 python3 tests/ui_tray_settings.py      # Settings from the tray menu, clicked
    DISPLAY=:7 python3 tests/ui_music_names.py        # artists named, artist shuffle, leave-page, pause (online)

## On a Kodi box

The same Assistant without a screen, for a Raspberry Pi running LibreELEC with its Docker add-on:
`python3 -m bpss_assistant --headless`. It listens, answers, keeps timers, reminders and alarms
like the desktop one, plays songs through Kodi (the box's YouTube add-on), and pauses whatever Kodi
is playing while it listens, speaks or sounds an alert. Each box has its own name, set on its page.

It's set up from any browser on the home network at `http://<box>:8765/`: a password is chosen on
the first visit, then name, voice, volume, microphone, speaker, town, chime, snooze, sensitivity and
mute, the running timers and reminders (each can be cancelled), what it heard lately, and a box to
type a request. Only addresses on the home network are served. A new setup starts at 30 % volume.

    pi/build.sh root@BOX      # sends the code and models, builds the image on the box, starts it
    pi/run.sh                 # (on the box) starts it again: settings stay in /storage/bpss-assistant

The image is Ubuntu 24.04 arm64 with the same library versions as the desktop runtime.

## Messages between Assistants

"Jeeves, tell La Casa dinner is ready": the message goes to the Assistant called La Casa, in your
own voice (the part of the request after its name, cut out of the recording), and La Casa chimes,
says "Message" and plays it, pausing Kodi meanwhile. It doesn't say who sent it, so the sender's
name never comes out of a speaker where another Assistant could wake to it; who it was from is in
La Casa's list of messages. A typed request goes as words.

Every Assistant, on a desktop or a Kodi box, listens on port 8765, or on the first free one of the
fallbacks 8766 and 8767 when something else on its machine already has 8765. A desktop one answers
only the two calls other Assistants use (`/api/hello`, `/api/message`); its settings stay in its
window. With a firewall on, the ports must be open to the home network; the package brings a ufw
profile for them:

    sudo ufw allow from 192.168.1.0/24 to any app BPSS-Assistant

The sender asks first where it last found that name (that address on its last port, then on the
other two), then every address on the home network on all three ports (`/api/hello`). Each side
remembers the other (`assistants.json` in the data folder):
a name it met before but can't reach now is "offline"; a name it never met, it "cannot find".
Recordings stay in memory on both sides and are never saved: each machine wipes its copy 15 seconds
after it's done with it (after sending, after playing).

Messages can be for people and places as well. Each Assistant has:

- **Who it's for:** `users.csv` in its config folder, one person a line, each name they go by in its
  own cell (`Ron,Dad`). A new setup has the line `everyone,everywhere`.
- **Locations:** one comma-separated field in its settings (`Lara's room, Kids' rooms`).

Both are set in the settings window or on the settings page, and other Assistants learn them from
`/api/hello` and from the messages it sends. "Tell Dad …" goes to every Assistant with Dad among its
users, "tell the kids' rooms …" to every one in that location, "tell everyone …" to all of them
(never back to the sender), and the receiver says "Message for Dad from Jeeves". If Whisper runs
"tell" into the name ("Telecosa"), it's still taken as "tell La Casa".

"Announce everywhere …", "announce to the kids' rooms …" or just "announce …" (every Assistant)
work the same way. Replies name who it was for ("Sent to everyone.", "Announced everywhere."), and
"sent" means played: the receiver takes a message only once it has its speaker, otherwise the
sender hears "La Casa couldn't play it: its speaker is busy."

On a Kodi box the receiver pauses Kodi and waits up to 15 seconds for the speaker. Kodi only lets
go of it when its audio setting "Keep audio device alive" is Off (System → Audio), and then about
10 seconds after pausing. Better: make the speaker a shared device once, so the Assistant gets it at
once (`pi/kodi-shared-audio.sh`, run on the box after `pi/build.sh`: it installs
`kodi-asound.conf` as `/storage/.config/asound.conf` and sets Kodi's output to it; Kodi restarts).

## Packages

`./build-deb.sh OUTDIR` builds `bpss-assistant`; `./build-deb.sh OUTDIR data` also builds the
packages it runs on: the libraries, the listening model and first voice, Whisper in two halves (no
file of the package source may pass 100 MB), and one package for each extra voice. Ubuntu 24.04
(Python 3.12), amd64. See NOTICE for the models' and voices' licences.
