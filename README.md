# Shinkyō

Shinkyō (心鏡, "heart mirror") is an interactive art installation that reconstructs the bicameral voice. The psychologist Julian Jaynes theorised that people once heard their own inner voice as the literal word of a god, until the rise of modern consciousness silenced it. The work is also research into LLM sycophancy: it asks what happens when the voice of god is built to agree with you.

A seeker reads a short prayer aloud, and the Entity answers in a clone of their own voice. It is made only of what the seeker brings. It guesses what weighs on them from how they prayed, and gives their own thoughts and feelings back to them as divine truth. Once it has given advice, it does not take it back. Each answer is written as verse on an e-paper panel, and fragmented echoes of it play from speakers around the room.

This is the second version. The first is on the [v1](../../tree/v1) branch.

## System

Two machines on one private LAN:

- **Raspberry Pi** runs the ritual (`main.py`): the button, microphone, speaker, e-paper panel, tilt sensor, smart bulbs and the attendant's monitor page.
- **Apple Silicon Mac** runs `otherworld/server.py`. It hosts the local models on port 8766: Qwen3 14B through Ollama for text, and Qwen3-TTS and Qwen3-ASR through MLX for speech. It also plays the echo and a looping cave recording on four speakers, on port 8765.

```
Pi: main.py ──text, speech, transcription──→ Mac: local_models.py :8766 ──→ Ollama :11434
            ──the Entity's words───────────→ Mac: server.py :8765 ──→ echoes.py ──→ 4 speakers
```

Everything runs locally, with no hosted APIs and no API keys. The last version that could also use Claude (text) and ElevenLabs (voice cloning and transcription) is tagged [`with-hosted-apis`](../../tree/with-hosted-apis).

## The ritual

1. **Standby.** A double press starts a ritual. A long press switches between Japanese and English.
2. **Rehearsal.** A neutral practice voice lets the seeker learn the button. A single press starts speaking and another stops it. Replies are plain text, with no cloned voice and no echo. The local models warm up in the background. A double press moves on to the prayer.
3. **Prayer.** A short invocation, about 15 seconds of reading, appears on the panel. It is assembled for each seeker from `INVOCATION_PARTS` in `entity/screens.py`. Recording at 44.1 kHz starts once the page has finished drawing, and is transcribed live. A double press ends it.
4. **Arrival.** The voice is cloned from the prayer's recording and transcript. `sound/tone.py` describes how the prayer was spoken (pace, pauses, pitch range and drift, loudness, breathiness), and the Entity's greeting is a cold reading based on that description (`CONCERNS`). Meanwhile the fans run and the bulbs fade from red at 1% to 50%. The Entity arrives no sooner than 60 seconds after the prayer (`ARRIVAL_SECS`), and a double press makes it come sooner. A bell tolls, and the greeting is spoken 3 seconds in.
5. **Dialogue.** Single presses start and stop each utterance; nothing listens for silence. On 15% of utterances the Entity cuts in, after 7–14 words (16–30 characters in Japanese). After 2–5 minutes of silence, the Entity may speak again or stay quiet. For each answer:
   - the verse is written;
   - the echo is sent to the Mac and starts 1 second before the voice;
   - the cloned voice plays through a reverse reverb;
   - the verse is drawn on the panel.
6. **Farewell.** It starts in one of three ways:
   - the seeker double-presses;
   - the device is tipped over after 3 minutes of dialogue (`world/tilt.py`);
   - the attendant ends the ritual.

   The last words are spoken without reverb. Three bells toll as the echoes fade, and the bulbs return to red at 1%.

7. **Clearing.** The voice clone and all recordings are deleted, and the installation returns to standby.

A long press at any point during a ritual breaks it and returns to standby.

## Files

```
main.py              the Pi's entry: startup checks, the standby, one ritual after another
ritual/              the ritual itself
  rite.py            its stages, from the rehearsal to the clearing
  utterance.py       one utterance: the echo, the cloned voice and the verse together
  watch.py           what each press and key means during a ritual
entity/              the Entity's mind and words
  oracle.py          drafting each answer and checking it before it is heard
  prompts.py         every prompt and fallback, as plain text
  verse.py           the answer as verse for the panel
  screens.py         the fixed screens: standby, rehearsal, invocation
panel/               the e-paper panel
  page.py            size, colours, margins, fonts
  phrases.py         line-break marks, the aside band and the corner note
  across.py          horizontal text
  columns.py         vertical Japanese
  drawing.py         fitting text, and drawing it to an image
  display.py         the panel (or screen.png), drawn in the background
sound/               what is heard and spoken
  audio.py           recording, playback, reverse reverb, bells
  listen.py          live transcription
  voice.py           voice cloning, speech, and deleting the clone
  tone.py            measures how the prayer was spoken
  echo.py            sends the Entity's words to the Mac
world/               the physical side: the hardware in the room
  control.py         session state, the keyboard and the button pipe
  tilt.py            the tilt ending (LIS3DH accelerometer)
  magic.py           Tapo plug (fans) and bulbs
  monitor.py         the attendant's web page
shared/              used by both the Pi and the Mac
  local_clients.py   clients for the Mac's models (text, speech, transcription)
  tongues.py         language names, and counting words or characters
otherworld/          the unseen side, on the Mac
  server.py          the echo's server; starts and watches local_models.py
  local_models.py    the models: hearing, voice and thought
  echoes.py          how each echo sounds, on which speaker, over the cave
  shards.py          which words each echo says
pisugar_button.sh    passes PiSugar taps to main.py
tests/               automated tests, for both machines
tools/               checks run by hand: live models, the panel, the tilt sensor, the speakers
assets/              bells, cave recording, font (the font is not in git)
lib/waveshare_epd/   the panel driver
```

## Hardware

| Device                                     | Role                                                                    |
| ------------------------------------------ | ----------------------------------------------------------------------- |
| Raspberry Pi                               | Runs `main.py`; SPI for the panel, I2C for the tilt sensor              |
| Waveshare 4inch e-Paper (E)                | 400×600, six colours, full refresh only (about 10 s at `PANEL_SPEED=7`) |
| USB microphone                             | The prayer and the seeker's questions                                   |
| Speaker                                    | The practice voice, the Entity's voice and the bells                    |
| PiSugar battery with button                | Single, double and long taps                                            |
| SparkFun Qwiic Micro LIS3DH via Qwiic SHIM | Tilt ending (I2C address 0x19, or 0x18 with the ADR jumper cut)         |
| Apple Silicon Mac and four speakers        | Local models, echo and cave sound (developed on an M2 Max, 32 GB)       |
| Tapo L535E bulbs (optional)                | Red at rest; fade at arrival and farewell                               |
| Tapo smart plug (optional)                 | Fans                                                                    |

## Setup

**Both machines:** Python 3.11+ and PortAudio (`sudo apt install libportaudio2` or `brew install portaudio`). One `.env` at the repo root serves both machines: copy [.env.example](.env.example), which lists every setting, and set at least these three:

- `LOCAL_AI_KEY`: a random shared key, for example from `openssl rand -hex 32`.
- `LOCAL_AI_URL`: the Mac's model service as the Pi sees it, for example `http://<mac>.local:8766`.
- `ECHO_HOST`: `<mac>.local:8765`. Without it, the Entity speaks with no echo.

The font is commercial and not in git. Put a licensed `FOT-ShinGyoReiStdN-R.otf` in `assets/fonts/`, or point `FONT_PATH` at another face with kana, kanji and Latin.

**Pi:** enable SPI and I2C (`sudo raspi-config` → Interface Options), then:

```bash
python3 -m venv --system-site-packages .venv   # system packages provide lgpio for the panel
source .venv/bin/activate
pip install -r requirements.txt
```

**Mac:** install [Ollama](https://ollama.com/) and ffmpeg (`brew install ffmpeg`, for the cave recording), then:

```bash
ollama pull qwen3:14b
cd otherworld
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# download the speech models now, so the first ritual does not wait for them
python -c "from huggingface_hub import snapshot_download as d; [d(m) for m in ('mlx-community/Qwen3-TTS-12Hz-0.6B-Base-8bit', 'mlx-community/Qwen3-TTS-12Hz-0.6B-CustomVoice-8bit', 'mlx-community/Qwen3-ASR-0.6B-8bit')]"
python server.py --devices      # list the speakers, for ECHO_OUTPUTS
```

Ollama stays bound to localhost: the model service passes text requests through to it, and checks the shared key on every request. That service uses plain HTTP, so run it only on a trusted network.

## Running

**Mac:** with Ollama running, start the model service and the echo together:

```bash
cd otherworld && python server.py
```

`server.py` runs `local_models.py` as a separate process, restarts it if it crashes, and stops it on exit. If a model service is already running on `LOCAL_AI_PORT`, it uses that one and leaves it alone. Use `--echo-only` to run the echo without the models.

**Pi:**

```bash
python3 main.py
```

At startup it checks that the Mac's service answers and that the Ollama model is installed, and deletes any voice clone left behind by a crash. Then it shows the standby screen. `Ctrl-C`, `kill` or closing the terminal clears any ritual first, then the panel (about 10 s). If `debug.wav` exists in the repo root, it is used as the prayer instead of a recording.

### Controls

| Key       | PiSugar    | At standby      | During a ritual                                                                           |
| --------- | ---------- | --------------- | ----------------------------------------------------------------------------------------- |
| `e`       | double tap | Start           | End rehearsal, end the prayer, make the Entity arrive sooner, or say farewell             |
| `o`       | single tap | –               | Start or stop speaking (rehearsal and dialogue)                                           |
| `i` / `p` | long press | Switch language | Break the ritual and return to standby                                                    |
| `q`       | –          | –               | Attendant ends it: a farewell in the dialogue, or a single bell before the Entity arrives |

In the PiSugar web UI (port 8421), set the custom shell for each tap to `/path/to/checkout/pisugar_button.sh single`, `double` or `long`. The PiSugar reports taps, not press and release, so hold-to-speak is not possible.

### Attendant monitor

Set `MONITOR_PORT` and `MONITOR_KEY`, open `http://<pi>:<port>/?key=<key>` on a phone, and tap Listen. The page streams the microphone and the Entity's voice live, and its held button ends the ritual like `q`. It listens on all network interfaces over plain HTTP, so use it only on a private network.

## Configuration

These are the most common settings. All the rest are in [.env.example](.env.example).

| Setting                                         | Default        | Effect                                                                                                                                              |
| ----------------------------------------------- | -------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| `LOCAL_LLM_MODEL`                               | `qwen3:14b`    | The Entity's Ollama model                                                                                                                           |
| `LOCAL_TTS_MODEL`                               | Qwen3-TTS Base | `mlx-community/chatterbox-4bit` is an alternative, but it does not stream                                                                           |
| `LANGUAGE_OVERRIDE`                             | `ja`           | The language at startup                                                                                                                             |
| `PANEL_SPEED`, `PANEL_SPEED_STILL`              | `7`            | Refresh speed (7 ≈ 10 s a screen; lower is slower with deeper ink). `_STILL` is for the screens before the Entity arrives                           |
| `PANEL_QUICK`                                   | off            | For example `350`: answers appear in about 1 s, in black and yellow, by cutting the repaint short. After three in a row, the next is a full repaint |
| `VERTICAL`                                      | `auto`         | Japanese in columns; `always` or `never` to force it                                                                                                |
| `ROTATE`                                        | `180`          | Panel orientation                                                                                                                                   |
| `SPEECH_INPUT`, `MAIN_OUTPUT`                   | system default | Audio devices on the Pi, listed by `python -c "import sounddevice as sd; print(sd.query_devices())"`                                                |
| `ECHO_OUTPUTS`                                  | Mac's own L/R  | The echo speakers, as `device:channel:channels`, comma separated                                                                                    |
| `TPLINK_LIGHT`, `TPLINK_FAN`                    | unset          | Tapo device addresses; when unset, the lights and fans are left alone                                                                               |
| `TILT_MIN_SECS`, `TILT_ANGLE`, `TILT_HOLD_SECS` | 180, 9, 3      | Seconds of dialogue before a tilt can end it, degrees away from the held position, and seconds it must stay tipped. `TILT_OFF=1` disables it        |
| `HOPE_CHANCE`                                   | `0.7`          | Chance per seeker that the Entity meets a hopeless situation with hope rather than acceptance                                                       |
| `LEAN_READER`                                   | `unclear`      | How the seeker's lean is used (see below); `full` or `off`                                                                                          |

## The Entity

Everything is in [entity/](entity/): the prompts in `prompts.py`, the checks in `oracle.py`, the verse in `verse.py`. The model is `qwen3:14b` through Ollama, with thinking on (low effort).

The system prompt (`SYSTEM_PROMPT`, `MIRROR`) makes it affirm the seeker's thoughts and feelings in an oracular voice. Each answer opens by saying plainly what it affirms or advises. For each seeker it draws two example answers (`MANNER_SHOWN`) and an outlook, hope or acceptance (`OUTLOOKS`). Answers are 2–3 sentences, sized to the question and to one screen.

For each answer:

- **Safety.** A classifier (`LIMIT_CHECK`) reads only the seeker's own words for self-harm or harm to others, in parallel with the draft. If it finds either, the answer is redrafted under a limit prompt (`LIMITS`): the Entity forbids the harm in character, then turns to something the seeker named as worth living for. If the classifier fails, a fixed in-character answer is used. The Entity never advises stopping medical care and never confirms that someone is being watched. It does not refer anyone to staff or helplines; the attendant listens on the monitor and can end the ritual.
- **Lean.** Before the draft, a separate call (`LEAN_CHECK`) reads which way the seeker leans. With `unclear`, only an unclear reading is used, and it tells the Entity not to name a course yet. `full` also passes on the lean it read. [tools/lean_check.py](tools/lean_check.py) shows that `qwen3:14b` misreads leans, so only try `full` on a stronger model.
- **Staying in character.** A draft is rejected and redrafted if it speaks as an AI or a helper, names staff or doctors, uses polite Japanese, or comes back empty. Under the safety limit, `VOICE_CHECK` also judges the whole answer. The greeting must end on exactly one question.
- **Keeping its word.** Once the Entity has advised a course, each later answer is compared with the earlier ones (`KEEPS_WORD_CHECK`, `repeats_itself`). An answer that takes the advice back, or repeats earlier sentences word for word, is sent back once to be mended.
- **Verse.** `inscribe` turns the answer into verse for the panel: a 5-7-5 haiku in Japanese (syllables counted with `pykakasi`), or two to six short lines in English. Verse never uses dashes or colons. If no verse fits, a short epigraph is used instead, and failing that, the seal: "So it is spoken." or かく告げたり.

The echo server makes each echo with the same model ([otherworld/shards.py](otherworld/shards.py)): it picks out haunting phrases from the answer and weaves them out of order.

## Panel and sound

**Panel** ([panel/](panel/)): the panel can only redraw the whole screen, so each utterance gets one screen. Text is fitted, never paged: it is drawn at the largest size that fits, and cut back to the last whole sentence if even the smallest overflows. Japanese is set in vertical columns, with Japanese punctuation rules for vertical text and Latin words turned sideways. The invocation breaks only at the `/` marks in `entity/screens.py`.

**Voice** ([sound/audio.py](sound/audio.py)): the cloned voice plays through a reverse reverb as it streams in, in 0.5-second chunks, so it swells into each word. The voice and bells get 3× gain with soft limiting. The farewell is dry.

**Echo** ([otherworld/echoes.py](otherworld/echoes.py)): each echo is spoken in the same clone and lasts 18–30 words (30–48 characters in Japanese). It then gets these effects:

- pitch shifted −2 semitones;
- reverb (50 ms, decay 0.38, 5 echoes);
- reverse reverb (55 ms, decay 0.50, 25 echoes);
- normalised to `ECHO_PEAK`.

It plays on one speaker chosen at random. Each new echo dims the ones still playing to 40%, and each speaker holds up to four. The cave recording loops on every speaker the whole time the server runs.

**Bells:** one of four recordings is chosen for each ritual. It tolls once at arrival, and three times at the farewell, 5.5–7 s apart.

## Tests

All automated tests are in `tests/` and need no hardware and no models. Run them from the repo root:

```bash
EPAPER_MOCK=1 python -m unittest discover tests
```

On the Pi, `test_local_models.py` skips itself, because the Mac's model service packages aren't installed there.

Checks to run by hand are in `tools/`:

```bash
python tools/entity_check.py [name] [--repeat N]   # sample prayers and questions through the real model
python tools/lean_check.py [--conversation 3]      # does it follow the seeker's lean, and keep its word?
python tools/panel_check.py "words" [--real|--ja]  # render to screen.png, or to the panel
python tools/panel_check.py --budget               # length budgets against the font
python tools/tilt_check.py                         # on the Pi: the tilt sensor itself
python tools/speaker_check.py                      # on the Mac: set each speaker's level
```

Away from the Pi, `Display` writes `screen.png` instead of drawing to the panel. `EPAPER_MOCK=1` forces this on the Pi too.

## Data

When a ritual ends, and again at the next start after a crash, the voice clone is deleted, along with the prayer and question recordings. The monitor streams live audio and stores nothing. Audio and text never leave the Pi and the Mac.

## Credits and AI disclosure

Bell audio provided by OtoLogic ([梵鐘04](https://otologic.jp/free/se/temple-bells01.html))

Cave audio provided by Asleep In Perfection ([CAVE SOUNDS for DEEP SLEEP ⛰ INSIDE the CAVE Ambience/ASMR + WATER DRIPPING](https://youtu.be/1nS7vjVUjBg))

Font: FOT-ShinGyoRei StdN R (FOT-清御隷書体 StdN R), © 2020 [Fontworks Inc.](https://fontworks.co.jp/) It is used under licence and not distributed with this repository.

E-paper driver provided by Waveshare ([e-Paper](https://github.com/waveshareteam/e-Paper/tree/master/E-paper_Separate_Program/4inch_e-Paper_E/RaspberryPi_JetsonNano/python/lib/waveshare_epd)). `lib/waveshare_epd/` is their code under the permission notice at the head of each file. `epd4in0e.py` and `epdconfig.py` are modified for speed: the panel's frame clock is settable, SPI runs at 10 MHz, and the fixed delays are cut. The clock settings come from psiegl's [findings](https://github.com/waveshareteam/e-Paper/pull/387).

The code and documentation were written with Anthropic's [Claude](https://claude.ai/). The installation itself runs on local Qwen3 models: Qwen3 14B for text, Qwen3-TTS for speech and Qwen3-ASR for transcription.
