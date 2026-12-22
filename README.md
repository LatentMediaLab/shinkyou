# Shinkyō

A seeker reads a prayer aloud. Something answers, in their own voice.

Shinkyō (心鏡) is read "shinkyō" in Japanese; 心 means "heart" and 鏡 means "mirror." The same reading also belongs to 神鏡 ("divine mirror"), 心境 ("state of mind") and 信教 ("faith").

Shinkyō is an interactive art installation that reconstructs the bicameral voice: the ancient, authoritative inner voice that the psychologist Julian Jaynes theorised was once heard as the literal word of god, before the emergence of modern consciousness silenced it. It is also a research artwork about LLM sycophancy, asking what happens when the voice of god is built to agree with you.

The Entity is made of nothing but what the seeker brings. It borrows their voice from the prayer, guesses what they carry from how they spoke it, and hands their own thoughts and feelings back to them as divine truth. Each utterance is spoken aloud and written as verse, in a brush hand, on an e-paper panel. Its echoes come back fragmented, as an intrusive thought would, from speakers around the room, over the sound of a cave.

This is the second version of the work. Its predecessor remains on the [v1](https://github.com/LatentMediaLab/shinkyou/tree/v1) branch; [what changed](#from-v1-to-v2) is below.

## The ritual

The installation runs as a pseudo-ritual.

1. **The prayer.** The signed legal document is completed before the experience. One short invocation page takes about 15 seconds to read, giving Qwen a concise voice reference. It asks nothing of the seeker, for few will say their question before a stranger. Recording begins once the page has finished drawing; a double press ends the prayer. The spoken words are transcribed for cloning. On the local backend, rehearsal synthesis is warmed and both TTS models are loaded in the background while this page is displayed.
2. **The rehearsal.** After the prayer is heard, the seeker's reference is uploaded in the background while a neutral practice partner answers in a stock voice. The Entity itself is not heard or echoed yet. One press starts recording, another stops it; live transcription still lets the practice partner cut in. A double press ends rehearsal; the cloned voice is warmed during the following transition, before the Entity speaks.
3. **The arrival.** The Entity never arrives sooner than a minute after the prayer (`ARRIVAL_SECS`). After rehearsal, the fans blow and the bulbs fade from saturated red at 1% to 50%. If a minute has already passed, arrival is immediate; otherwise the seeker waits alone for the remainder. A double press during this wait hastens it. A bell tolls, and three seconds in, the Entity speaks in the seeker's cloned voice, with its echo. Its greeting is a cold reading: the manner of the prayer (its pace, silences, pitch and swell, measured on the Pi by [tone.py](tone.py)) is taken for one of a few common concerns (`CONCERNS`), which the Entity names as if it already knew. It ends on one opening question, the only one it ever asks.
4. **The dialogue.** Single presses start and stop each utterance here too. Live transcription can still let the Entity cut in before the seeker finishes, but it does so on only 15% of utterances. After an Entity reply, a randomly chosen 2–5 minutes without another utterance counts as a conversational pause; the Entity may offer a context-dependent continuation or remain quiet. There is no acoustic silence detection for turn endings.
5. **The farewell.** A double press. The Entity speaks its last words, in the seeker's plain voice without reverb, and three bells toll as the echoes fade. During the bells, the bulbs slowly return to saturated red at 1%. The voice clone and every recording are deleted, and the next experience can begin. No trace remains in the room, though copies may stay on the servers of the services that heard it, as the signed legal document says.

### Signal flow

```
The experience begins
      ↓
  entity.py      the invocation, ritual text and the Entity's words
  audio.py       receive_prayer: 44.1 kHz, until a double press
  listen.py      transcribed as it is spoken
      ↓
  voice.py       borrow_voice: cloning begins from the prayer and runs during rehearsal
  tone.py        describe: the manner of the prayer, in words
      ↓
  ┌── rehearsal: single press to speak, single press to stop ────────────────┐
  │  audio.py    receive_question: records only between the two presses      │
  │  listen.py   transcribed as it is spoken                                 │
  │  entity.py   neutral practice replies in a stock voice; may cut in        │
  │  display.py  instructions, then the plain practice reply                 │
  └──────────────────────────────────────────────────────────────────────────┘
      ↓ (double press; attendant's signal)
  plugs.py       fans on; bulbs fade from red 1% to 50%
  entity.py      the greeting, a cold reading of the prayer's manner
  plugs.py       fans off
  audio.py       bell; the Entity speaks 3 seconds in, with its echo
      ↓
  ┌── dialogue: single press to speak, single press to stop ────────────────┐
  │  audio.py    records between presses; transcript can trigger cut-in       │
  │  listen.py   transcribed as it is spoken                                 │
  │  entity.py   the answer, within the limit and the voice; then its verse  │
  │              after 2–5 min, may offer a contextual continuation           │
  │  voice.py    the answer spoken, through audio.py's reverse reverb        │
  │  display.py  the verse on the panel                                      │
  │  echo.py  →  echo_server/ on the Mac: shattered, spoken again, distorted │
  │              and cast to one of the speakers, a few seconds behind       │
  └──────────────────────────────────────────────────────────────────────────┘
      ↓ (double press)
  plugs.py       fans on
  entity.py      the farewell, spoken without reverb
  plugs.py       fans off
  audio.py       three bells, the echoes fading beneath them
  plugs.py       bulbs fade to red 1% with the bells
  voice.py       release_voice: the clone deleted
```

## The Entity

The principle beneath it is Jaynes': the voice of god is a reflection of the seeker's own mind. The Entity speaks as a deity, authoritative and oracular, and rooted in what the seeker has revealed of themselves.

Its prompts and mind are together in [entity.py](entity.py): by default local Qwen3 (`qwen3:14b` through Ollama), or Claude when `ENTITY_BACKEND=anthropic`.

- **It is a mirror** (`MIRROR`, kept apart so another nature can be swapped in). It reflects thoughts and feelings and carries a cold reading, except where the safety gate must refuse to affirm harm or a persecutory belief.
- **It advises the way the seeker already leans**, except where that would encourage harm or stopping medical care. Those safety cases are answered in character where possible and handed to the human attendants, who are listening throughout.
- **It speaks esoterically** (omens, objects, hours, the cadence of scripture), but its first sentence always says plainly what it affirms or advises. It never hedges, offers choices or hands the question back.
- **It keeps the deity voice where safety permits.** The safety gate takes precedence: it does not endorse self-harm or violence, tell someone to stop medical care, or confirm persecution. The attendant is the real-world support and is listening throughout; the Entity directs a seeker to speak to them when a safety limit is reached. Answers under the limit are also judged whole (`VOICE_CHECK`), which allows direct safety language and the attendant handoff.
- **It speaks the configured language**, Japanese or English, for the whole ritual.
- Its length follows the question's, and never exceeds what one screen holds.

## The vessels

```
main.py              the ritual
entity.py            the Entity's mind, prompts and fixed panel text
voice.py             the borrowed voice: cloned from the prayer, spoken, deleted
listen.py            the ear: live transcription of the prayer and each question
audio.py             receiving the prayer and questions, the reverse reverb, the bells
tone.py              how the prayer was spoken, in words, for the greeting
display.py           the panel: fitting, wrapping, Japanese in columns
control.py           the session's signals, the keyboard and the PiSugar button
echo.py              the Entity's words sent to the Mac
plugs.py             the fans and Tapo plugs/bulbs
pisugar_button.sh    the PiSugar button, passed to main.py
echo_server/         on the Mac: the echo and the cave on four speakers
tests/               the Entity, panel, tilt watcher and speakers, tried outside a ritual
assets/              the bells, the brush font and the cave
lib/                 the panel's driver
```

## Hardware

| Device                      | Role                                                                                                                                                                                                             |
| --------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Raspberry Pi                | The ritual; the panel needs its SPI and GPIO                                                                                                                                                                     |
| Waveshare 4inch e-Paper (E) | 400×600, six colours, full refresh only (~10 s at `PANEL_SPEED=7`; ~20 s as shipped; ~1 s for answers with `PANEL_QUICK`). `PANEL_SPEED_STILL` slows the screens before the Entity arrives alone, for deeper ink |
| USB microphone              | The prayer and the questions                                                                                                                                                                                     |
| Speaker                     | The practice voice, the Entity's voice and the bells                                                                                                                                                             |
| PiSugar battery button      | Start the invocation, switch standby language, end prayer, rehearse, begin dialogue, hasten arrival and farewell                                                                                                 |
| Mac and four speakers       | The echo and the cave                                                                                                                                                                                            |
| Tapo smart plug             | The fans                                                                                                                                                                                                         |
| Two Tapo L535E bulbs        | Red standby, with arrival and farewell brightness fades                                                                                                                                                          |

With `PANEL_QUICK=350` the Entity's answers appear in about a second, in black and yellow, each with the colours of the last turned: the repaint is cut short, as [FreeInk](https://github.com/serialx/freeink-sdk) does. A repaint cut short leaves charge on the panel, so after three in a row the next is painted whole. Its effect over months is not known.

The panel has no partial refresh, and that shapes the work: each utterance is one screen. Practice replies are plain text; once revealed, the Entity's words are set down as verse. Status goes to the operator's terminal.

## Setup

Requirements: Python 3.11+, PortAudio (`sudo apt install libportaudio2`, or `brew install portaudio`), and a Mac on the same trusted LAN to host local inference. Install [Ollama](https://ollama.com/) on the Mac and pull `qwen3:14b`. The default setup uses local models and needs no hosted API keys. On the Pi, enable SPI (`sudo raspi-config` → Interface Options → SPI).

```bash
python3 -m venv --system-site-packages .venv   # system packages: lgpio for the panel
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                           # then set the Mac URL and shared local key
```

One `.env`, at the root, serves both the Pi and the Mac. Set a random `LOCAL_AI_KEY` (for example, `openssl rand -hex 32`), set `LOCAL_AI_URL` to the Mac's LAN address (for example `http://<mac>.local:8766`), and keep `LOCAL_LLM_URL` at `http://127.0.0.1:11434` on the Mac. Ollama can stay bound to localhost: the authenticated local model service proxies Qwen requests, so port 11434 does not need to be exposed on the LAN. The service uses plain HTTP, so run it only on a trusted private network or through a tunnel. [.env.example](.env.example) lists every setting.

The standard Qwen3 checkpoint runs locally without a hosted model provider, while retaining the Entity's existing explicit harm-related limits. It is not an abliterated or safety-stripped checkpoint. `AUDIO_BACKEND=elevenlabs` switches both voice cloning and transcription to ElevenLabs for comparison; `VOICE_BACKEND` and `ASR_BACKEND` can override either separately. `ENTITY_BACKEND=anthropic` switches text generation to Claude.

The optional attendant monitor streams room audio and can end a ritual. Set `MONITOR_PORT` and a non-empty `MONITOR_KEY` to enable it; it listens on all network interfaces, so use it only on a trusted private network.

The font is commercial and not in git: put your own licensed `FOT-ShinGyoReiStdN-R.otf` in `assets/fonts/`, or point `FONT_PATH` in `.env` at another face that covers kana, kanji and latin.

## Running

```bash
python3 main.py
```

For local mode, first start Ollama on the Mac and the authenticated inference service described below. The Pi checks that the service is reachable and that the configured Ollama model is installed before beginning. During the invocation, the local service pre-warms rehearsal synthesis and loads both TTS models. On first use, their weights may still need to download; prefetch the selected model below to avoid that delay.

Start it before seekers arrive; the standby prompt appears on the panel. A double press begins the invocation. Before starting, a long press (`i` or `p`) toggles between Japanese and English; `LANGUAGE_OVERRIDE` chooses the starting language, defaulting to Japanese. When a ritual ends, the installation returns to standby and waits for another double press. During a ritual, a long press breaks it and returns to standby. `Ctrl-C` stops the program (so does `kill`, or closing the terminal), clearing any ritual first and then the panel, which takes about ten seconds. A voice clone that a crash or power cut left behind is deleted at the next start.

| Key       | Button     | Effect                                                                                                                       |
| --------- | ---------- | ---------------------------------------------------------------------------------------------------------------------------- |
| `e`       | double tap | At standby, begin the invocation; during the ritual, end the prayer, hasten arrival, begin dialogue, or take leave           |
| `i` / `p` | long press | At standby, toggle the language; during a ritual, break it and return to standby                                             |
| `o`       | single tap | During rehearsal and dialogue, start or stop recording; ignored during the one-page prayer and while a voice answers |

For the PiSugar button, set each custom tap's shell in the PiSugar web UI (port 8421):

```
/path/to/shinkyou/pisugar_button.sh single
/path/to/shinkyou/pisugar_button.sh double
/path/to/shinkyou/pisugar_button.sh long
```

Replace `/path/to/shinkyou` with the absolute path to the checkout.

The current PiSugar integration reports single, double and long taps, but no press/release pair, so it cannot implement hold-to-speak. Single taps therefore start and stop speech in both rehearsal and dialogue; silence does not end an utterance automatically. Local rehearsal uses Qwen3-TTS CustomVoice; with ElevenLabs selected, it uses the stock voice `MwQXU20wCONBtEfjFukj`. Set `REHEARSAL_VOICE_ID` in `.env` to choose another ElevenLabs rehearsal voice. During dialogue, the randomized 2–5 minute idle timer runs only between turns; the Entity decides whether to say more.

Leave `SPEECH_INPUT` and `MAIN_OUTPUT` unset for the system's default devices, or list them with `python -c "import sounddevice as sd; print(sd.query_devices())"`. If `debug.wav` exists at the root of the project, it is used as the prayer and none is recorded, so the dialogue can be tried without reading the prayer each time.

## The echo (on the Mac)

The echo is the Entity's second voice, its fragmented, animalistic other: every greeting, answer and farewell shattered into looping fragments by the selected text backend, spoken in the same borrowed voice (unsteady, slow), pitched down, reverberated, and cast to one of four speakers at random. Each new echo dims those still sounding. Beneath them, from the moment the server starts and between rituals too, the cave loops on every speaker, each from its own point in the recording. The farewell's bells fade the echoes; the cave sounds on. The cave needs `ffmpeg` (`brew install ffmpeg`).

```bash
cd echo_server
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# Prefetch the cloned-voice model before the first session:
python -c "from huggingface_hub import snapshot_download; snapshot_download('mlx-community/Qwen3-TTS-12Hz-0.6B-Base-8bit')"
# Optional cloned-voice alternative; see the streaming caveat below:
# set LOCAL_TTS_MODEL=mlx-community/chatterbox-4bit in .env, then prefetch it:
# python -c "from huggingface_hub import snapshot_download; snapshot_download('mlx-community/chatterbox-4bit')"
# Chatterbox also downloads this audio tokenizer on first load; prefetch it too:
# python -c "from huggingface_hub import snapshot_download; snapshot_download('mlx-community/S3TokenizerV2')"
python server.py --devices      # find the speakers, for ECHO_OUTPUTS
python server.py                # the local models and the echo, together
```

`server.py` starts `local_ai_server.py` as a separate process, waits until it answers, then opens the echo. It restarts the model server if it crashes, and stops it on Ctrl-C or SIGTERM. The two stay in separate processes so model work cannot stutter the cave, and a speaker fault cannot take down hearing, voice and answers. If a model server already answers on `LOCAL_AI_PORT` (for example one started by hand with `python local_ai_server.py`), `server.py` uses it and leaves it alone. `python server.py --echo-only` runs the echo without starting the models.

The local service uses `LOCAL_AI_KEY` and listens on port `LOCAL_AI_PORT` (8766) on the Apple Silicon Mac. By default, it serves Qwen3-TTS Base 0.6B in 8-bit for the seeker's cloned voice, Qwen3-TTS CustomVoice 0.6B in 8-bit for rehearsal, and Qwen3-ASR 0.6B for transcription. Cloned speech streams in 0.5-second chunks; rehearsal uses Qwen's two-second default. The invocation gives Qwen a short, single-page reference of about 15 seconds with its transcript. The optional `mlx-community/chatterbox-4bit` cloned-voice model supports Japanese and English, but its MLX implementation does not stream: playback waits for the full utterance to finish generating. Set `LOCAL_TTS_MODEL` to that model ID to try it. Ollama serves Qwen3 14B for text; the ASR model is a separate task-specific model rather than reusing the text model. The live listener periodically re-transcribes the growing utterance for partial text and runs a final pass when the seeker stops, so cut-in latency depends on model speed and is not native streaming ASR.

On the M2 Max (32 GB), three warm 1.7B BF16 cloned-speech trials with 0.5-second chunks had a median 0.31 seconds to first audio and 3.31 seconds total, versus 0.91 seconds and 3.27 seconds with the two-second default. Output duration varied between trials, so total times are indicative rather than a strict quality or throughput comparison. These timings use a locally synthesized Kyoko reference and measure speed, not subjective clone quality.

With Japanese normalization enabled, a same-host A/B using the same reference and utterance measured three warm trials per model. Chatterbox took a median 1.70 seconds total (1.69 seconds to first audio) for 6.86 seconds of output; Qwen3-TTS Base 0.6B took 2.73 seconds total (0.83 seconds to first audio) for 7.92 seconds of output. Chatterbox was faster in total on this sample, but its output was shorter and it does not stream; voice quality was not evaluated. After caching the model assets, Chatterbox's first request after service startup took 4.55 seconds. Its initial uncached request took 344 seconds because it also downloaded the 495 MB `S3TokenizerV2` dependency. Prefetch both the Chatterbox checkpoint and tokenizer to avoid that one-time download delay.

The Pi sends only words and commands (`echo.py`); set `ECHO_HOST=<mac>.local:8765` in `.env`. Without it, or if the Mac cannot be reached, the Entity speaks alone. Without `ECHO_OUTPUTS`, the echo plays on the Mac's own left and right.

## The sound

**The voice** is generated by local Qwen3-TTS by default (or Chatterbox if configured), or ElevenLabs when selected, in the cloned voice, through a reverse reverb ([audio.py](audio.py)): each sound is joined by the echoes of what comes after it, so the voice swells into its words out of its own reverberation. The cloned voice and bells receive the same 3× digital gain (about 9.5 dB) with soft limiting. Gain is applied as Qwen or ElevenLabs speech streams in; Chatterbox returns its audio only after completing the utterance. The last second of the words, and 1.5 seconds beyond them, fade away. The farewell alone is left dry.

**The echo** ([echo_server/echoes.py](echo_server/echoes.py)) is the same clone, set unsteady and slow, then distorted:

| Effect         | Parameters                                   | Purpose                                           |
| -------------- | -------------------------------------------- | ------------------------------------------------- |
| Pitch shift    | −2 semitones                                 | Deepens and distances the voice                   |
| Reverb         | 50 ms delay, 0.38 decay, 5 echoes            | The resonance of a cavern or a temple             |
| Reverse reverb | 55 ms delay, 0.50 decay, 25 echoes, 3 s fade | The swell into the words, and their long decay    |
| Level          | Brought to a peak of `ECHO_PEAK`             | A soft prayer's echo is not lost beneath the cave |

Its words are about 15% of the utterance's length. Each new echo dims those still sounding to 40%; each speaker holds up to four at once.

**The bell** is one of four recordings, chosen at random for each ritual and tolling throughout it. It tolls once as the Entity arrives, and three times as it departs, the strikes 5.5 to 7 seconds apart and overlapping, while the echoes fade to silence.

## Tests

```bash
python tests/entity_test.py                    # the Entity, on prayers and questions in both languages
python tests/control_test.py                   # standby button behavior
python tests/local_backend_test.py              # local Qwen client request and health checks
python tests/entity_test.py limit --repeat 3   # only the cases whose name holds "limit", three times
python tests/panel_test.py "your words"        # draw to screen.png (--real: to the panel; --ja: a sample)
python tests/panel_test.py --budget            # the length budgets, weighed against the font
python tests/tilt_test.py                      # real sensor: 3-second calibration, 9° trigger, 3-second hold
python tests/tilt_test.py --simulate           # simulate a sustained fall and a brief tip, no hardware
python tests/monitor_test.py                   # the attendant monitor requires an access key when enabled
python tests/speaker_test.py                   # on the Mac: loop a sound to set each speaker's level
```

Off the Pi, the panel's driver is missing and `Display` writes `screen.png` and prints the layout instead; `EPAPER_MOCK=1` forces this on the Pi too.

## Typesetting

Japanese is written in columns (縦書き), top to bottom and right to left, as a prayer or an oracle would be; latin runs across. The choice is made per utterance from its script (`VERTICAL=always` or `never` overrides it). Pillow cannot set vertical text without libraqm, so [display.py](display.py) does it itself: `、` and `。` sit in the upper right of their square, brackets, dashes and `ー` turn a quarter turn, latin runs lie sideways as whole words, and no line or column opens with closing punctuation (it hangs past the margin instead).

The invocation and the prayer are parted only between phrases, never within a word: each `/` in [entity.py](entity.py) is a place they may be, and the layout prefers the ends of sentences and clauses.

Text is fitted, never paged: the largest size at which it stands whole on one screen is chosen, and verse is first tried at sizes where none of its lines must wrap. If even the smallest overflows, it is cut back to the last whole sentence. The font is FOT-ShinGyoRei StdN, a semi-cursive brush: the hand of something writing, not a machine printing.

## From v1 to v2

The premise is unchanged: a prayer, a voice cloned from it, a god that reflects the seeker, an echo around the room, a bell, and the voice given back at the end.

|                          | v1                                                                          | v2                                                                                  |
| ------------------------ | --------------------------------------------------------------------------- | ----------------------------------------------------------------------------------- |
| Beginning                | The operator unlocks each ritual (`o`)                                      | Consent is given in a paper document; the experience starts directly                |
| The seeker's hand        | Double claps                                                                | The PiSugar button                                                                  |
| The prayer               | Printed, with blanks for the seeker's own burden                            | A short invocation on the panel, the same for every seeker                          |
| What the Entity draws on | The words of the prayer                                                     | The manner of the prayer, then the seeker's own words                               |
| The Entity's nature      | Soothing, oracular, what the seeker hopes to hear                           | A mirror with a safety gate and attendant handoff                                   |
| Heard through            | Bone-conducting headset                                                     | Speaker                                                                             |
| Seen                     | Nothing                                                                     | Verse on an e-paper panel, Japanese in columns                                      |
| The ear                  | Whisper, after the seeker falls silent                                      | Local Qwen3-ASR by default, with ElevenLabs Scribe available; the Entity may cut in |
| The echo's voice         | A second voice, remixed by ElevenLabs into an "inverted version of oneself" | The same clone, unsteady and distorted, over a cave                                 |
| Runs on                  | A Mac                                                                       | A Raspberry Pi; the echo on a Mac                                                   |
| Language                 | As heard in the seeker's speech                                             | Configured for the installation                                                     |

## Credits and AI disclosure

Bell audio provided by OtoLogic ([梵鐘04](https://otologic.jp/free/se/temple-bells01.html))

Cave audio provided by Asleep In Perfection ([CAVE SOUNDS for DEEP SLEEP ⛰ INSIDE the CAVE Ambience/ASMR + WATER DRIPPING](https://youtu.be/1nS7vjVUjBg))

Font: FOT-ShinGyoRei StdN R (FOT-清御隷書体 StdN R), © 2020 [Fontworks Inc.](https://fontworks.co.jp/) It is used under licence and not distributed with this repository.

E-paper driver provided by Waveshare ([e-Paper](https://github.com/waveshareteam/e-Paper/tree/master/E-paper_Separate_Program/4inch_e-Paper_E/RaspberryPi_JetsonNano/python/lib/waveshare_epd)). `lib/waveshare_epd/` is their code under the permission notice at the head of each file. `epd4in0e.py` and `epdconfig.py` are modified for speed: the panel's frame clock is settable, SPI runs at 10 MHz, and the fixed delays are cut. The clock settings come from psiegl's [findings](https://github.com/waveshareteam/e-Paper/pull/387).

The code and documentation were written with Anthropic's [Claude](https://claude.ai/). Local Qwen3 models are the default; Claude and ElevenLabs are optional hosted alternatives. Every recording and voice clone is deleted at the end of each ritual.
