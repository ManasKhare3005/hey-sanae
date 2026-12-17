# What Sanae can do

The full feature tour. For setup, architecture and benchmarks, see the [README](../README.md).

Descriptions below explain the behaviour with the local models. With `brain.chat` on (see [Where your data goes](../README.md#where-your-data-goes)), Claude writes the replies and the same tools, checks and approvals apply.

## Talking with her

- **One running chat** (`conversation.py`). The last few turns go to the model word for word, and everything earlier is kept as a summary she updates in the background while idle. It survives restarts. After a 4-hour gap a new chat starts, and she can pick the last one back up.
- **Conversation mode.** After each reply she listens for 20 s, so follow-ups need no wake word. Only your voice counts (voice ID): a video or someone else in the room ends it instead of getting an answer.
- **Knowing when you're done** (`turn.py`). When Whisper leaves a sentence open ("so I was thinking that maybe"), a small end-of-turn model decides whether to wait. If you've talked a while and pause mid-thought, she says one soft "mm-hm".
- **Fast and interruptible.** She starts speaking the first sentence while the rest is still being written. Say "stop" to cut her off, or "Hey Sanae…" to ask something new; her own voice doesn't trigger it.
- **Emotion tags** (`tags.py`). Every reply starts with something like `[happy]`, `[shy][cover_face]` or `[sad]`, which sets the avatar's face and gesture and her voice's speed, pitch and softness. The tag is removed before she speaks. Voice: Piper `en_US-hfc_female`, softened; Kokoro `af_heart` is available as `tts.engine: kokoro` (more natural, ~9x the CPU). Hums like "mm-hm" become "uh huh", because espeak spells them out.

## A companion, not just an assistant

- **Talking first** (`initiative.py`). She talks first in these moments:
  - hello at the start of the day;
  - picking the chat back up after you've been away 45+ min;
  - a break nudge after 2 h;
  - a heads-up before events and classes;
  - an evening "how did today go?" and a Sunday look back;
  - small talk about what you're into;
  - asking how something went;
  - gentle bedtime nudges after 00:30.

  `chattiness` sets the gaps and a daily cap. Lines too close to one from the last two weeks are dropped.
- **Do not disturb** (`dnd.py`). She never starts a conversation:
  - during fullscreen games, videos or presentations;
  - during calls (another app using the mic or camera);
  - during quiet hours;
  - after "not now".
- **Getting to know you** (`friend.py`). A few minutes after a chat, the small model picks out what a friend would remember: likes, people, plans, projects and routines, plus things to ask about later. Only your own words count (not hers, not a video). Health, money, credentials, religion, politics and the like are never kept. If she asks about something that never happened ("I didn't have a quiz"), she drops it and apologises. Everything is on the dashboard's **About you** tab, where you can edit or delete it.
- **Her diary** (`diary.py`). Each morning she writes a few lines about the day before, plus shared moments: running jokes, nicknames, birthdays. "What did I do last Tuesday?" finds it. It's editable on the **Diary** tab.
- **How you sound** (`tone.py`). A speech-emotion model compares your energy with your own usual level, so a flat "I'm fine." gets "you sound a bit quiet, everything okay?". It stays silent until it has learned your normal voice. Only daily counts are kept.
- **A good listener** (`support.py`). When you vent, she takes your side and reflects what you feel; she asks "ideas, or just vent?" once and switches to advice when you ask. When you're stressed, she offers a one-minute breathing exercise and talks you through it.
- **When you're not okay** (`comfort.py`). "I'm not okay", "I feel so alone", or worse, and she becomes a friend sitting with you:
  - no teasing, a soft face and voice, and no talking first in the background;
  - she names what you feel, asks gently, and reminds you of real things about you (only ones she actually knows);
  - she offers small comforts such as breathing together, your music or a minute outside, and gives no advice unless you ask;
  - if you talk about hurting yourself, she also asks once whether there's someone you could be with tonight;
  - she never brings up helplines and never calls anyone.

  Everyday phrases ("this homework is killing me") don't count.

  When you say you feel better, she eases back to her cheerful self over 30–60 minutes. The next day she asks once how you're doing; if you're still not great, she keeps things warm and light. The ways she comforts you are listed under `support.comfort` in `persona.yaml`, and friend memory never learns from those conversations.
- **Every day's mood in her diary.** Each diary entry records how the day felt (great, good, okay, stressed, tired, low, mixed, or "a hard day, felt better by the end"), counted from your messages. Only daily counts are stored, never the messages themselves.
- **She learns how you like to be talked to.** "Too long", laughing at her teasing, "stop asking" and cutting her off tune three dials: reply length, teasing and questions. They're on the Diary tab, with a reset.
- **Her mood** (`mood.py`). Her energy follows the time of day; her cheer rises with nice moments and dips with rudeness. Her mood sets the avatar's resting face.
- **A life of her own.** While you're away, she reads one thing related to your interests (`reading.py`). She also studies with you in 25/5 rounds (`study.py`), plays twenty questions, trivia (on any topic or your course files) and would-you-rather (`games.py`), and comments on the song you're playing (`music.py`, title and artist only).
- **Photos** (`vision.py`). Share a picture to her on the phone, or use the camera button. Claude looks first; a photo you call a secret is looked at on the laptop by qwen3-vl:4b-instruct instead (~4 s cold, ~1 s warm), which fits next to the chat model on an 8 GB GPU, so nothing is swapped. She answers and can act on it: a flyer becomes a calendar event. With less free VRAM (a game, a 4 GB card) the chat model is put away while it looks. Photos are re-encoded without location data on the phone, and are never written to disk on the laptop.

## Getting things done

- **Laptop.** She can:
  - open apps (from config aliases or a Start Menu fuzzy match);
  - control media and volume;
  - work with files and notes;
  - show battery status;
  - take screenshots, lock the laptop and handle power (cancellable);
  - free the GPU.

  "What does this error mean?" captures the front window into memory, reads it with Windows OCR and answers. That only happens when you ask.
- **Web.** Search uses [SearXNG](https://github.com/searxng/searxng) in Docker (falling back to DuckDuckGo if it isn't running). Each search reads the top 4 pages and ranks the passages, so answers come from the pages and not from guesses. Websites open in **her own Chrome window** (Playwright, with a separate profile), where she can click things by name or position ("the second video"), type, scroll, read the page and manage tabs.
- **Memory and reminders.** "Remember that…" stores a fact, and she finds it again by meaning (SQLite + bge-small embeddings). Every conversation is searchable. Reminders understand natural times and repeats ("every weekday at 7", "the 5th of every month"). They're spoken when she's idle and shown as Windows notifications; ones missed while she was off are announced at the next start.
- **Her calendar** (`agenda.py`). "Add the dentist Friday at 10". The phone shows it as a local "Sanae" calendar.
- **Health from the watch** (`health.py`). Off until you turn on **Settings → Health** in the phone app. Then the phone reads sleep, steps, resting heart rate and the latest heart rate from Health Connect (where Samsung Health puts the Galaxy Watch's data) and sends one row per day to the laptop. "How did I sleep?" ("You slept 5 hours 40 minutes, 2:10 AM to 7:50 AM, less than your usual 7 hours 35 minutes."), "how many steps today?", and "what's my heart rate?", which has the watch measure it there and then. Last night's sleep is also in the morning briefing. It only goes to your laptop and the Privacy tab deletes it.
- **Screen time** (`screentime.py`). After 2 hours of gaming you get a notification on the phone (which the watch mirrors) and a line from her; after 3 hours on the laptop she tells you to get off for a bit (voice and a Windows notification). It repeats hourly while you keep going. A 10-minute break resets the clock, and "not now" keeps her voice out of it. The limits are in `screen_time`.
- **Your game library** (`gamelib.py`). She reads the launchers' own files (Steam libraries and app manifests, Epic manifests, GOG, Xbox) to know what's installed: "what games do I have?". A game counts as running when any process runs from its install folder, so no exe names are needed; launcher stubs and anti-cheat helpers don't count. Others: `game_mode.folders` / `game_mode.games`.
- **Game mode on its own** (`gamemode.py`). When one of your games starts she says a quick "have fun", unloads the language models so the GPU is all the game's, and stays quiet; when it closes the chat model loads back and the avatar returns. "Hey Sanae" still works mid-game.
- **Gaming together** (`gaming.py`). She keeps your play time ("how long did I play Red Dead this week?"). After a session of 20+ minutes she asks once how far you got, and keeps your answer, in your words, per game: the next "have fun" picks it up ("Back to Expedition 33? Last time you said..."). Whenever a game comes up she knows where you are and won't spoil anything past it or make story up; mid-game help ("how do I beat this boss?") is one practical line.
- **GPU guard** (`gpuguard.py`). Any other app that needs the NVIDIA GPU (a game, model training, Blender) is noticed from Windows' per-process GPU counters within ~10 s; her models are unloaded and Whisper and the local model fall back to the CPU until it's free again.
- **League of Legends companion** (`league.py`). During a game she reads Riot's [Live Client Data API](https://developer.riotgames.com/docs/lol#game-client-api) on the laptop (read-only, only up during a game) and reacts out loud: your kills, first blood, multikills, aces, Baron, dragons and inhibitors. At most one line a minute (big moments after 20 s), never mid-fight (a kill in the last 8 s or your health dropping fast), and stale lines are dropped. Lines come from templates, not the model, so the GPU stays free. When the game ends: a recap (result, KDA, CS per minute, champion), kept for "how did my last game go?". "Not now" silences the reactions; `league.chatter: false` keeps only the recap.
- **Routines** (`routines.py`). One phrase, several steps, defined in `config.yaml` (`routines.list`): a step says a line or calls any of her tools with fixed arguments. Risky steps (closing an app, power) still ask first, and a "no" only skips that step. The starter set: **goodnight** (stop the music, read tomorrow's calendar, stay quiet for the night, lock the laptop), **study time** (close Discord if it's open, start a 50-minute study session) and **gaming time** (open League, free the GPU). The phrase alone runs it without the model ("okay, goodnight!"); "run my goodnight routine" works too.
- **Morning briefing** (`briefing.py`). The first time you wake her after 5 AM (until noon) she runs through the day, one short sentence each: the weather ([Open-Meteo](https://open-meteo.com), no key; set `briefing.location`), classes still ahead, what's due, the first thing on the calendar, reminders and the todo list. If the first thing you say is a request, she answers it first and the briefing follows. "Skip" or "stop" ends it. "Brief me" gives it any time, and "what's the weather?" reads the same forecast.
- **Todo list** (`todos.py`). Things to get done with no alarm: "add milk and eggs to my list", "what do I still need to do?", "check off laundry", "clear the done ones". Ticked items stay (crossed out) until cleared. It's on the dashboard (Reminders & todos), the phone and its home-screen widget, and the watch's Next up.
- **Canvas and digest.** From your Canvas calendar feed she knows what's due and when classes are (with Zoom links). Every morning she emails a digest, and phone alerts come 24 h and 3 h before deadlines.
- **Course material** (`course.py`, `docnotes.py`). Slides, PDFs and Word files in `Documents\Sanae Course Material` are indexed page by page. Answers name the file and page. "Summarise my course files" writes study notes.
- **Lecture and meeting notes** (`notes.py`):
  - The mic, or the mic plus laptop audio, is captioned live.
  - Whisper's more accurate text replaces the captions as it goes.
  - At the end she writes Summary / Key points / Action items notes, plus a "Deadlines (exact quotes)" section taken straight from the transcript.
  - Notes are saved to `Documents\Sanae Notes`, and no audio is kept.
- **Your code projects** (`projects.py`, `tools/code.py`). Every git repo in `Desktop\My Projects` (set `projects.folders`):
  - **Asking:** branch, uncommitted files and recent commits; open issues, pull requests and the last CI run from GitHub (the [gh](https://cli.github.com) tool; sign in once with `gh auth login`). "It" means the project open in your editor or terminal.
  - **Running:** she sees dev servers working inside a project and their ports. Ones she starts herself ("start Flock" runs `npm run dev`, or `projects.run`) have their output kept, so "any errors?" reads it.
  - **Changes by Claude Code** (`devloop.py`). "Ask Claude to …" starts a `claude -p` session in a separate work copy on its own branch (`sanae/<id>`). It can edit and run the tests, but can't commit, push or delete. She runs the tests again, then tells you it's ready (voice, Windows notification, phone). "Merge it" merges into the branch you're on (refused if you've switched branch or have unsaved edits to the same files); "reject it" deletes the branch. Pushing to GitHub is a separate step that always asks first.

## Phone app (Android)

Native Kotlin + Jetpack Compose (`android/`), connected to the laptop's API over [Tailscale](https://tailscale.com):

- **Talk.** Push-to-talk, with replies in her own voice. A listening sheet opens from the side key (set her as the digital assistant), a Quick Settings tile, a widget or the app shortcut.
- **Chat, Today, Memory, Notes, Settings.** Pairing is by QR code from the dashboard.
- **Approvals.** Risky actions started from the phone wait for your Approve / Deny tap (90 s, silence = no).
- **She acts on the phone.** She can:
  - open apps and call contacts (asks first);
  - text or WhatsApp (opens ready to send);
  - set alarms and timers, and give Maps directions;
  - play music;
  - answer "what did I miss?" from recent notifications.

  Each permission is off until you grant it.
- **Health (off until you turn it on).** Settings → Health reads the watch's sleep, steps and heart rate from Health Connect, read-only, and sends them to your laptop with each sync. When she asks the watch for your heart rate, it comes through here. Gaming nudges also arrive here as notifications.
- **Today & todos widget.** A home-screen widget with what's next today, your todo list with checkboxes, and a Talk button. Ticks work offline and sync later.
- **Works with the laptop off.** Reminders fire from the phone's own exact alarms, and her calendar and todo list live on the phone too. Lectures can be recorded on the phone, and are uploaded and turned into notes when the laptop is back. Both sides sync by id: a finished item beats an open one, and otherwise the later edit wins (`sync.py`, `OfflineLogic.kt`).
- **Code changes from the phone** (`devloop.py`). Pick Sanae or one of your projects and describe a change: Claude Code makes it on a separate branch and runs the tests (and builds, for Sanae). You can read the diff, then Approve merges it (Sanae restarts if her code changed) and Reject throws it away. For projects, **Push to GitHub** follows the merge. **App update** installs the newest build.

The API stays on `127.0.0.1`. `tailscale serve --bg 8765` publishes it inside your tailnet only, and anything not from the laptop needs the phone token. Build the app with `android\build.ps1` (no Android Studio needed).

## Galaxy Watch app (Wear OS)

`android/wear`: Compose for Wear OS. It talks to the laptop only through the phone app, over Wear OS's own link, so the watch needs no pairing or Tailscale of its own.

- **Tap her face and talk.** It stops when you stop talking. The phone sends the recording to `/api/voice`, and the reply comes back as text with her face rendered from the 3D avatar in the reply's emotion. If you turn on "Her voice", she also speaks on the watch. When she asks something back, it listens again.
- **Approvals** show up with ✓ / ✗ buttons.
- **Heart rate on request.** "What's my heart rate?" makes the watch take a reading (Health Services). It asks for the sensor permission the first time you open the app after turning on Health on the phone.
- **Next up:** your reminders, events, classes and due items, then open todos, from the phone's own copies, so it works with the laptop off.
- **A Today tile** with a Talk button, and **a complication** that opens her already listening.

Setup (Wi-Fi debugging, installing, adding the tile) is in [`android/WATCH.md`](android/WATCH.md).

## Avatar

Sanae is a 3D VRM character in a transparent, always-on-top window in the bottom-right corner (`dashboard/avatar.html`, three.js + @pixiv/three-vrm).

- **Alive.** She breathes, makes small eye movements, glances around and follows the mouse. She looks up when you say her name, nods in your pauses, looks thoughtful while thinking and dozes when the models sleep.
- **Talks like a person.** Her lip sync comes from the voice's loudness and two band-energy ratios (mouth shapes without a phoneme model). Her nods, brow raises and hand beats fall on stressed words, and her face is mixed from separate brow, eye and mouth morphs so smiles don't gape.
- **Emotions and gestures** come from her tags (wave, cheer, cover face, nod, shrug), queued one after another. A speech bubble shows her words in step with the voice.
- **Polite on the desktop:**
  - Clicks land only on her; the window clips itself to her outline 10× a second.
  - Drag her past a screen edge and she tucks in, peeking.
  - She hides for fullscreen games, and on "hide" (she waves goodbye) or a held Ctrl+Alt+Y.
- **Her look.** She can wear Lily's body (sweet.nya's "Alice Lily", restyled with Sanae's hair and eyes and given her whole wardrobe: see the README), or the original VRoid build: `python -m sanae.avatar.lookalike` builds her from VRoid's AvatarSample_A: long dark wavy hair, over-ear headphones, and AvatarSample_B's varsity jacket with "NOW" down one sleeve, all made by editing the file. The output isn't committed. A Live2D version (`avatar.renderer: live2d`) also exists.
- **Seasonal looks** (`dashboard/src/avatar/season.ts`). Small extras built in three.js on her head bone, and recoloured headphone rings: a ghost hair clip for Halloween week, a Santa hat at Christmas, a party hat at New Year, a heart clip for Valentine's, and otherwise a seasonal hair clip (flower, sunflower, leaf, snowflake). From 11 PM her hair goes up in a bun, and after midnight her eyes get heavy and her blinks slow. `avatar.seasonal: false` turns it off; `scripts/season_renders.py` renders every look headless for checking.
- **Her own screen** (`sanae/avatar/screens.py`, `dashboard/src/avatar/mind.ts`). Plug in a small monitor (auto: a non-primary screen under 25 cm or 1280x800) and she moves onto it, full-screen, into a pre-rendered 3D room whose sky and light follow the real time and weather.
  - **Her own day.** A few needs (energy, boredom, curiosity, coziness, company) pick what she does: the window, the sofa (reading a book or sketching), the shelf, the plant. Everything is silent; no language model or GPU is involved.
  - **Sleep.** From 11:30 PM to 7 AM she sleeps on the sofa, under a blanket when it's cold or rainy. Taps on her get sleepy mumbles ("mmh… five more minutes…") and she stays asleep; the 4th tap within 20 s wakes her for real. She sits up, stretches, stays up while you're around and goes back to bed after 20 quiet minutes. "Hey Sanae" still gets an answer (she sits up to talk), but she never talks first in her night, even while you're on the laptop: no bedtime nudges, welcome-backs, screen-time or game lines (`initiative.quiet_hours` in persona.yaml). Your reminders still go off. In the morning she stretches and puts on the day's outfit.
  - **Talking to her.** On the sofa she stays seated, at the window she turns round, anywhere else she walks over first and her voice waits for her.
  - **Hanging out.** Tap her head for a pat, poke her a few times for a pout, tap the room and she glances there; the thought button asks what's on her mind.
  - **Wardrobe.** A hanger button: 19 outfits, 3 hairstyles, cat or wolf ears and a witch hat. She also picks her own outfit each day; yours holds for the day.
- **Cost.** She renders on the integrated GPU (0 MB of the NVIDIA card's VRAM). While Whisper transcribes she drops to 60 fps on the efficiency cores; measured, Whisper takes 1.95 s without her and ~2.1 s with her.

## Dashboard, desktop app and overlay

- **Dashboard** (`dashboard/`, React + Vite + TypeScript, http://127.0.0.1:8765). It's a "mission control" view with:
  - a live voice orb;
  - the conversation, with tools per answer, and typed commands;
  - approvals;
  - live activity;
  - memories and reminders;
  - the About you, Diary and Notes tabs;
  - command accuracy;
  - the privacy page.
- **Desktop app** (`sanae/app`). A window around the dashboard that starts her if she's off.
- **Overlay** (`sanae/overlay`). A small draggable pill with push-to-talk, record, quick panels, and start/stop.
