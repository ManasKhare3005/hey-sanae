<div align="center">

<img src="docs/images/sanae.png" alt="Sanae, a 3D anime-style character with long dark hair, headphones and a varsity jacket" height="340">

# Hey Sanae

**A voice companion that lives on your laptop, with her own face, memory and opinions.**

Say "Hey Sanae" and she listens, acts on your laptop and phone, and answers out loud.<br>
She remembers your days, notices when you sound flat, and sometimes speaks first.<br>
On a small second screen she lives in her own 3D room, even when you're not talking to her.

[What she does](#what-she-does) · [Screenshots](#screenshots) · [Architecture](#architecture) · [Setup](#setup) · [Benchmarks](#benchmarks) · [Full feature tour](docs/FEATURES.md)

![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![Kotlin](https://img.shields.io/badge/Kotlin-Compose-7F52FF?logo=kotlin&logoColor=white)
![React](https://img.shields.io/badge/React-TypeScript-3178C6?logo=react&logoColor=white)
![Ollama](https://img.shields.io/badge/LLM-Ollama-000000?logo=ollama&logoColor=white)
![Tests](https://img.shields.io/badge/tests-593%20passing-2EA44F)
![Platform](https://img.shields.io/badge/Windows%20%C2%B7%20Android%20%C2%B7%20Wear%20OS-555555)

</div>

> [!IMPORTANT]
> **Personal project, tuned for one machine.** Sanae is built and tested on one Windows laptop. The phone and watch apps pass their tests, but parts of them have had little or no time on real devices. Expect to adjust settings.

## What she does

| | |
|---|---|
| **Talk** | Wake word or Ctrl+Alt+Y, one running conversation, follow-ups without the wake word, interrupt her mid-sentence, an expressive cloned voice that follows her mood (with real giggles) |
| **Live on her own screen** | Plug in a small monitor and she gets her own 3D room: she wanders, reads and sketches on the sofa, watches the real weather through the window, picks an outfit each morning, and sleeps from 11:30 PM to 7 AM. Tap to pat or poke her; she only wakes up properly on the 4th tap |
| **Be a friend** | Learns what you like and what's coming up, keeps a diary, listens when you vent, studies with you, plays games, and starts conversations when the moment fits |
| **Game with you** | Finds the games you have installed (Steam, Epic, GOG, Xbox), gets out of the GPU's way while you play, keeps your play time, asks how far you got and never spoils past it |
| **Run your laptop** | Apps, media, volume, files, screenshots and power, plus web search that reads the pages and her own Chrome window to click around in |
| **Keep you on track** | Reminders, calendar, todos, Canvas deadlines, morning briefing, routines, lecture notes, questions about your course files |
| **Code with you** | Knows your git repos, GitHub issues and CI. "Ask Claude to fix the login bug" runs Claude Code on a branch; you approve the merge and the push |
| **Go with you** | An Android app with chat, approvals and photos; reminders, calendar and todos keep working with the laptop off. A Galaxy Watch app for tap-to-talk |
| **Ask first** | Risky actions need a clear "yes", and silence counts as no. Voice ID, sensitive topics kept out of memory, and a privacy page that exports or deletes everything |

The [full feature tour](docs/FEATURES.md) covers each of these, including comfort mode, photos, gaming together, seasonal looks and the avatar's lip sync.

## Screenshots

All images use made-up demo data. The dashboard runs the real API on a temporary database, the avatar is a headless render, and the phone and watch shots come from the app's snapshot tests.

**Dashboard**: live state, chat, approvals and activity.

![Sanae's dashboard showing her face, the current request, the chat and an activity feed](docs/images/dashboard.png)

<table>
<tr>
<td><img src="docs/images/dashboard-about.png" alt="About you tab listing learned likes, projects, routines and things she'll ask about"></td>
<td><img src="docs/images/dashboard-diary.png" alt="Diary tab with learned conversation dials, daily entries and shared moments"></td>
</tr>
<tr>
<td align="center"><b>What she's learned</b>: every fact can be edited or deleted</td>
<td align="center"><b>Her diary</b>: daily entries, shared moments, and how she's learned to talk to you</td>
</tr>
</table>

**Phone**: chat, today, shared activities, an exchange notebook, and cooking together.

![Five phone screens: chat, Today timeline, Us home, shared notebook and a recipe walkthrough](docs/images/phone.png)

**Watch**: tap her face, talk, and approve from your wrist.

![Four round watch screens: idle, listening, an answer and an approval prompt](docs/images/watch.png)

**Seasonal looks**: Halloween, Christmas, spring, autumn, and her hair up late at night.

![Five renders of Sanae with seasonal accessories](docs/images/seasons.png)

## Architecture

Everything runs in one Python process on the laptop, except the models served by Ollama, the optional Claude calls, and the avatar window and apps that connect to it.

```mermaid
flowchart TD
    subgraph hear [Hearing]
        MIC[Microphone] --> KWS["Wake word<br/>sherpa-onnx, 4 staggered streams"]
        KWS --> VAD["Recorder + end-of-turn model"]
        VAD --> STT["faster-whisper small.en<br/>GPU when free, else CPU<br/>hint: the chat going on"]
        VAD --> TONE["Tone of voice<br/>wav2vec2 ONNX"]
    end

    subgraph think [Agent]
        ROUTE["Direct routes<br/>commands that must not be fumbled"]
        CTX["Persona, running chat,<br/>memories, mood and tone notes"]
        SELECT["Tool selection<br/>only the families a request needs"]
        ROUTE --> LOOP
        CTX --> LOOP
        SELECT --> LOOP
        LOOP["Tool-calling loop"] --> SAFE["Safety gate + claim checks"]
    end

    STT --> ROUTE
    STT --> CTX
    STT --> SELECT
    TONE --> CTX

    LOOP <--> BRAIN{"Which model?"}
    BRAIN -->|"brain.chat on"| CLAUDE["Claude, through Claude Code"]
    BRAIN -->|"secrets, comfort mode,<br/>fallback, or brain.chat off"| QWEN["qwen3:4b-instruct on the GPU<br/>qwen3:8b for hard requests"]
    BRAIN -->|"background writing:<br/>summaries, diary, memory"| BGM["qwen3:8b, local<br/>Claude while a game has the GPU"]

    SAFE --> TOOLS["160+ tools: laptop, web, browser, calendar,<br/>reminders, notes, code, phone, games"]
    SAFE --> TTS["Qwen3-TTS voice clone on the GPU<br/>Piper on the CPU as fallback"]
    TTS --> SPK[Speakers]
    TTS -->|"loudness + mouth shapes"| AVATAR["3D avatar: three.js + VRM<br/>on the integrated GPU<br/>desktop corner or her own room"]

    TOOLS <--> DB[("SQLite + bge-small embeddings")]
    BG["Background: initiative, friend memory,<br/>diary, reading, reminders"] <--> DB
    BG --> LOOP

    SAFE --> API["FastAPI + WebSocket<br/>127.0.0.1:8765"]
    API --> DASH["Dashboard, desktop app, overlay"]
    API <-->|Tailscale| PHONE["Android app<br/>works offline, syncs by id"]
    PHONE <-->|"Wear OS Data Layer"| WATCH["Galaxy Watch app"]
```

### Design decisions

- **Code checks what the model says.** A reply that claims "I've set a reminder" with no tool call gets one correction. A reworded tool result is kept only if every time, date and number survived. Deadlines in notes are quoted word for word from the transcript.
- **Memory has to be earned.** A learned fact must rest on your own words, not hers or a video's. A follow-up must still be ahead of you. Health, money, credentials and similar topics are filtered out before anything is stored.
- **The GPU is yours first.** A guard reads Windows' per-process GPU counters: when a game, a training run or Blender needs the NVIDIA GPU, her models are unloaded at once and anything local runs on the CPU until it's free again. Game mode does the same for installed games. When the GPU is free, the chat model (3.1 GB), Whisper (0.6 GB) and the photo model (3.1 GB) share its 8 GB without swapping. The avatar renders on the integrated GPU, so it uses none of the NVIDIA card's memory.
- **She hears in context.** Whisper gets the last exchange of the chat as a hint, so a one-word answer to her question comes out as the word that fits ("husky" after "husky or golden retriever?", not "who's keys").
- **The phone is a real peer.** Reminders, events and todos live on both sides and merge by id: a finished item beats an open one, and otherwise the later edit wins.
- **Claude Code changes go through you.** It works in a separate copy on its own branch and can't commit, push or delete. Merging needs your approval, and pushing is a separate step.

### Where your data goes

The wake word, speech recognition, voice, tone model, memory and tools all run on the laptop. The language model depends on two settings in `config.yaml`:

| Setting | Effect |
|---|---|
| `brain.chat: true` **(shipped default)** | If Claude Code is installed and signed in, **Claude writes her replies, and your messages and memory context are sent to Anthropic.** This is an experiment that replaced the small local model because it invented things. Photos also go to Claude. Background writing (chat summaries, diary, friend memory) stays on the laptop's qwen3:8b (`brain.background: local`) unless a game or training run has the GPU. |
| `brain.cloud: true` **(shipped default)** | Allows Claude for background work such as the nightly look back. These calls redact names and private topics and are logged to `data/brain/`. |
| Both `false` | **Fully local.** Ollama answers everything, with the accuracy shown under [Benchmarks](#benchmarks). |

Even with Claude on, some things stay on the laptop: anything after "let this be a secret between us", comfort mode, and any request containing words from an earlier secret. Without Claude Code installed, she uses the local models.

Other network traffic: web searches and weather lookups when you ask for them, Canvas and email if you configure them, and Tailscale between your own devices.

## Setup

### You'll need

| | |
|---|---|
| **OS** | Windows 10 or 11 |
| **GPU** | NVIDIA with 4 GB VRAM or more (8 GB lets the chat, photo and speech models sit side by side) |
| **Memory and disk** | 16 GB RAM (32 GB recommended), about 15 GB free |
| **Optional** | Node.js (dashboard build), Docker Desktop (private search), Tailscale (phone and watch), Claude Code (smarter replies and code changes), `gh` (GitHub questions) |

### Install

```powershell
git clone https://github.com/ManasKhare3005/hey-sanae.git
cd hey-sanae
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

`setup.ps1` installs Python 3.11 and Ollama if they're missing, creates `.venv`, and downloads the speech models, the language models (`qwen3:4b-instruct`, `qwen3:8b`, and `qwen3-vl:4b-instruct` for private photos), the voices and the avatar runtime. It also builds the dashboard if Node.js is present, and starts SearXNG if Docker is running.

### Make her yours

```powershell
copy personal.example.yaml personal.yaml                 # your name and city (ignored by git)
.\.venv\Scripts\python -m sanae.avatar.lookalike         # build her 3D model from VRoid's sample
cd dashboard; npm run build; cd ..                       # put the model into the dashboard build
.\run.bat --enroll-voice                                 # record your voice once for voice ID
powershell -File scripts\setup_voice.ps1                # optional: her expressive voice (Qwen3-TTS, own venv)
```

**Lily as her body (optional).** Her current look is sweet.nya's free model Alice Lily, restyled with Sanae's hair and eyes and given Sanae's whole wardrobe. Download Lily from [Booth](https://booth.pm/en/items/6661966) into `data/avatar-candidates/lily/`, then:

```powershell
.\.venv\Scripts\python scripts\sanae3d\outfits_v2.py      # Sanae + every outfit, hairstyle and extra
.\.venv\Scripts\python scripts\sanae3d\lily_restyle.py    # Lily in Sanae's colours
.\.venv\Scripts\python scripts\sanae3d\lily_wardrobe.py   # the wardrobe moved onto Lily's body
```

and set `avatar.model: avatar/lily-sanae.vrm` in `config.yaml`. `avatar.seasonal_hats: false` keeps the holiday hats off her.

To go fully local, set `brain.chat` and `brain.cloud` to `false` in `config.yaml`. Add passwords and feed links, such as the Gmail app password or Canvas calendar URL, to `secrets.yaml`, which is also ignored by git.

### Run

| Command | What it does |
|---|---|
| `.\run.bat` | Voice mode: say "Hey Sanae" and talk |
| `.\run.bat --text` | Type instead of talking, with no mic needed |
| `.\run.bat --tray` | Background mode with a tray icon |
| `.\run.bat --wake-test` | Live wake word scores, for tuning |
| `.\run.bat --list-devices` | Mic and speaker ids for `config.yaml` |
| `install_shortcuts.ps1` | Desktop and Start Menu shortcuts |
| `install_autostart.ps1` | Start at login and restart on crash (`-Uninstall` removes it) |

The dashboard is at http://127.0.0.1:8765. Ollama must be running.

### Phone and watch

1. Build the apps with `android\build.ps1`. Android Studio isn't needed.
2. Run `tailscale serve --bg 8765` on the laptop. This publishes the API inside your tailnet only.
3. Open the dashboard's **Phone** tab and scan the pairing QR code with the app.
4. For the watch, follow [`android/WATCH.md`](android/WATCH.md).

### Things to try

- "What's due this week?" · "Remind me every month on the 5th to pay the insurance"
- "Open YouTube" → "Search for lofi music" → "Play the second video"
- "Take notes" … "Stop taking notes" · "What did the professor say about RDF schema?"
- "Ugh, today was a lot" · "What did I do last Tuesday?" · "Not now"
- "Let's play twenty questions" · "Study with me for an hour on networks"
- "What changed in my project this week?" · "Ask Claude to add dark mode" … "Merge it"
- On the phone, share a photo of a flyer: "add this to my calendar"

### Tuning and troubleshooting

| Problem | Fix |
|---|---|
| Wake word misses you or fires by accident | Adjust `wake_word.sherpa.threshold`, and check with `--wake-test`. Ctrl+Alt+Y always works |
| She cuts you off | Raise `audio.silence_s` |
| She doesn't notice you talking | Lower `audio.vad_sensitivity`, or set `audio.input_device` |
| She talks too much or too little | Set `chattiness` and quiet hours in `persona.yaml` |
| "Can't reach Ollama" | Open the Ollama app, or run `ollama serve` |
| Robotic voice | She's on the Piper fallback: run `scripts\setup_voice.ps1` for the Qwen3-TTS voice, and check that nothing else holds the GPU (her voice steps aside for games). The first sentence after start-up is Piper while the voice model loads |
| She mishears names | Say them once in a typed or spoken sentence; mid-chat she uses the conversation as a hint. Add tricky ones to `stt.prompt` |
| A game isn't detected | Add its folder to `game_mode.folders` (or its exe to `game_mode.games`) in `config.yaml` |
| Slow replies with the local model | Another app is using the GPU, so the GPU guard moved her to the CPU. That's on purpose; she speeds up when it's free |
| Anything else | Check `logs/sanae.log`. If she's stuck, thread stacks go to `logs/stacks.log` |

## Benchmarks

### On the current laptop

Spot checks on 2026-12-07: AMD Ryzen AI 7 350, 32 GB RAM, RTX 5070 Laptop 8 GB, Windows 11. The full benchmark below is from the previous laptop and hasn't been re-run yet.

| What | Result |
|---|---:|
| Transcribe a command, Whisper small.en on the GPU (fp16) | 0.11 s (CPU, 8 threads: 1.34 s) |
| Chat model `qwen3:4b-instruct`, fully on the GPU | ~95 tokens/s, 3.1 GB VRAM at 8k context |
| Planner `qwen3:8b`, fully on the GPU | ~55 tokens/s, 5.2 GB VRAM |
| Command accuracy (`python -m sanae.evals`, 104 commands, local) | 4b: 56% right tool, median 0.84 s; 8b: 45%, 1.05 s |
| Private photo, `qwen3-vl:4b-instruct` next to the chat model | 3.9 s cold, 1.1 s warm; 9/9 details on a test flyer |
| Hearing a one-word answer mid-chat (36 noisy synthetic clips) | 21/36 without the chat hint, 35/36 with it |

### On the previous laptop

Measured on 2026-11-01 with [`scripts/benchmark.py`](scripts/benchmark.py); raw results are in [`docs/benchmarks.json`](docs/benchmarks.json). **All of it is local:** Claude off, tools stubbed, temporary storage, and synthetic speech from Piper voices.

**Machine:** Intel i5-12450H (12 threads), 16 GB RAM, RTX 3050 Laptop 4 GB, Windows 11.

### Pipeline stages

| Stage | Engine | Median | 95th percentile |
|---|---|---:|---:|
| Wake word, per 80 ms frame | sherpa-onnx, 4 streams | 1.2 ms | 27 ms |
| Transcribe a short sentence | faster-whisper small.en, int8, 6 threads | 2.11 s | 2.17 s |
| Turn detection | Namo, DistilBERT int8 | 66 ms | 108 ms |
| Tone of voice | wav2vec2 int8 | 344 ms | 373 ms |
| Memory embedding | bge-small | 5 ms | 7 ms |
| Speak a sentence | Piper, CPU | 148 ms | 177 ms |

- **Transcription accuracy:** 4.6% word error rate, on 109 words of clean synthetic speech.
- **Voice speed:** Piper synthesizes about 17× faster than real time.
- **Chat model:** `qwen3:4b-instruct` loads in 6.8 s, uses 2.8 GB of VRAM, sits 100% on the GPU, and writes at about 41 tokens/s.

### End to end, local model

Time from the end of your sentence to her first spoken sentence being ready, over 20 requests with the real agent, persona and tool selection:

| Step | Median | 95th percentile |
|---|---:|---:|
| Whisper | 2.29 s | 2.55 s |
| Model to first sentence | 10.74 s | 18.15 s |
| Piper | 0.44 s | 0.74 s |
| **Total to first audio** | **13.35 s** | **22.31 s** |

> [!NOTE]
> **This run hit a known slow state.** Other apps were already holding 1.6 GB of VRAM, and prompts were read at a median of 723 tokens/s. Sanae's own check flagged slow prompts and reloaded the model. The accuracy run after that reload averaged 1.98 s per command, including tool calls, so 13 s isn't typical of a healthy load. VRAM pressure is the main risk on a 4 GB card.

### Command accuracy, local model

`python -m sanae.evals` runs 104 realistic commands with every tool stubbed.

| Metric | Result |
|---|---:|
| Right action | **47%** |
| Right action and details | **47%** |
| Median / 95th percentile time | 1.98 s / 3.83 s |

| Strong | Weak |
|---|---|
| Memory 6/6, conversation 6/6, screen 3/3, files 2/2, time 2/2 | Phone 2/15, web 2/12, canvas and day 1/7, calendar 1/5, apps and system 5/14 |

The most common failure is a reply claiming the action ("Done, the calculator's open") with no tool call. At least one request also overran the 4,096-token context. An earlier assistant with far less personality scored much higher on these commands, so the persona and larger prompts are the likely cause, though that hasn't been isolated. **Use Claude mode or expect misses with the local model, and treat this as the current top bug.**

### Wake word on synthetic speech

| Test | Result |
|---|---:|
| Detected, clean audio (72 calls, 6 voices) | 19% |
| Detected, noise 15 dB below the speech | 12.5% |
| False triggers (20 phrases, 6 voices, 6.5 min of speech) | 0 |

Detection varied widely with how each voice said the name: her own Piper voice was never detected, while others reached 3–4 of 4 with the spelling "Sanai". The test is unlikely to predict how she does with a real voice, and real-voice recall hasn't been measured yet. Use `--wake-test` on your own mic.

### Not re-measured in this run

These come from earlier measurements in October 2026, on the same laptop:

| What | Result |
|---|---|
| Whisper with the avatar on screen | 1.95 s → about 2.1 s |
| Avatar's use of the 3050's VRAM | 0 MB |
| Photo reply, local gemma3:4b swap (4 GB GPU) | 23 s after warm-up, 32 s cold |
| Chat turn through Claude Code | about 2 s with a pre-started process |

The Claude accuracy run wasn't done; `scripts/benchmark.py --claude` measures it on your plan.

## Project layout

```
sanae/            the assistant
  main.py           entry point: voice loop, text and tray modes
  agent.py          tool-calling loop, direct routes, claim checks, safety gate
  llm.py            Ollama client        claudemind.py  Claude as the model
  conversation.py   one running chat     memory.py      SQLite + embeddings
  initiative.py     talking first        friend.py      learning about you
  gpuguard.py       stepping off the GPU gamelib.py     the games you have installed
  tools/            what the model can call (@reg.tool)
  avatar/           avatar window, click-through, edge peek, model builder
dashboard/        React dashboard and avatar pages
android/          phone app (app/) and Galaxy Watch app (wear/)
evals/            the command accuracy test set
scripts/          benchmarks, README images, labs on a throwaway database
tests/            pytest suite: no mic, GPU, Ollama or Windows needed
persona.yaml      who she is
config.yaml       everything else
```

## Development

```powershell
.\.venv\Scripts\python -m pytest -q              # 593 tests
cd dashboard; npm run build                      # dashboard
android\build.ps1 -NoInstall                     # phone and watch apps
android\gradlew testDebugUnitTest                # Kotlin logic and screen snapshots
.\.venv\Scripts\python scripts\benchmark.py      # the numbers above
.\.venv\Scripts\python scripts\readme_shots.py   # the images above
```

Adding a tool:

```python
@reg.tool("Describe it for the LLM.", params={"city": {"type": "string"}}, risky=False)
def my_tool(city: str):
    return f"Result for {city}"
```

Mark anything destructive or outward-facing `risky=True` with a `confirm` message. Lab scripts must set `SANAE_LAB=1`, which makes the real `data/sanae.db` refuse to open.

## Roadmap

- Fix tool calling with the local model (56% on the new laptop)
- Re-run the full benchmark on the new laptop
- Measure wake word recall on real voices
- Try the phone and watch apps on more real-device use
- Google Calendar and Tasks through the Google APIs
- Demo video

## Credits and licences

This repository doesn't have a licence yet, so default copyright applies to its code. The parts below have their own terms:

- **LLMs:** Qwen3 and Qwen3-VL (Apache 2.0), through [Ollama](https://ollama.com). Optional: Claude, through [Claude Code](https://claude.com/claude-code).
- **Speech:** [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx), Qwen3-TTS (Apache 2.0) through [faster-qwen3-tts](https://pypi.org/project/faster-qwen3-tts/), [Piper](https://github.com/rhasspy/piper), Kokoro-82M (Apache 2.0), and Namo Turn Detector (Apache 2.0).
- **Tone of voice:** audeering's `wav2vec2-large-robust-12-ft-emotion-msp-dim`, **CC BY-NC-SA 4.0, non-commercial use only**.
- **Avatar:** built from VRoid AvatarSample_A and AvatarSample_B under [VRoid's sample model terms](https://vroid.pixiv.help/hc/en-us/articles/4402394424089). These aren't CC0, and the model and its images can't be redistributed for a fee. The built model isn't committed; the repo holds rendered images of her. This project isn't affiliated with or endorsed by pixiv or VRoid.
- **Lily:** "Alice Lily" by 今天来点蒸汽波 (sweet.nya), from [Booth](https://booth.pm/en/items/6661966), under the VN3 licence: modifying her and using her in software is allowed, redistributing the model isn't. Thank you! The model isn't committed; you download it yourself.
- **Wardrobe:** outfits and hairstyles adapted from VRoid Hub models whose terms allow alterations, including the Ao series by siroihakumai.
- **Her room:** furniture, textures and skies from [Poly Haven](https://polyhaven.com) (CC0); her movements retargeted from Quaternius' [Universal Animation Library](https://quaternius.com) (CC0).
- **Live2D option:** the Hiyori sample and Cubism Core (Live2D terms), downloaded by `setup.ps1` and not committed.
- **Also:** [SearXNG](https://github.com/searxng/searxng), [Open-Meteo](https://open-meteo.com), [three.js](https://threejs.org), [three-vrm](https://github.com/pixiv/three-vrm).
