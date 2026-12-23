"""
How the prayer was spoken. Every seeker reads the same words, so what is theirs is
the manner: the haste, the silences, the rise and fall. It is measured here, on the
Pi, and told to the Entity in plain words; the mind beneath hears no sound itself.

It is a likeness, not a diagnosis: the bounds below are broad, and only a manner
well outside the ordinary is told. Nothing is taken from how high the voice is, so
it says nothing of who is speaking.
"""

from __future__ import annotations

import re

import numpy as np
import soundfile as sf

from sound.audio import resample

RATE = 16000
HOP = 160        # 10 ms
FRAME = 640      # 40 ms
PITCH_RANGE = (70.0, 400.0)   # Hz
VOICED = 0.5     # how alike a frame must be to itself, one period on, to be voiced
PAUSE_SECS = 0.25
LONG_PAUSE_SECS = 1.3
# Less speech than this tells nothing of its manner.
LEAST_SPEECH_SECS = 5.0

# The ordinary pace of reading aloud, pauses left out: words a second, or (in a
# tongue without spaces) characters. Below is slow, above is hurried.
PACE = {"en": (2.2, 3.6), "ja": (4.0, 7.0)}

# measure: (below this, told so; above this, told so). Between the two is ordinary.
BOUNDS: dict[str, tuple[float, str, float, str]] = {
    "pauses": (0.10, "almost no pause for breath, one line run into the next",
               0.40, "many silences, the words held back and let go a few at a time"),
    "spread": (1.4, "a flat, level pitch that gives little away",
               4.5, "a pitch that moves widely, much feeling let through"),
    "pitch_drift": (-2.8, "a pitch that sank as the prayer went on",
                    2.0, "a pitch that rose as the prayer went on"),
    "swell": (-3.0, "a voice that faded towards the end",
              3.0, "a voice that grew stronger towards the end"),
    "voicing": (0.35, "a hushed, breathy voice, nearly a whisper",
                2.0, ""),
}


def _frames(x: np.ndarray) -> np.ndarray:
    return np.lib.stride_tricks.sliding_window_view(x, FRAME)[::HOP]


def _speech(frames: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    # (how loud each frame is in dB, whether it is speech): nearer the voice than the room.
    level = 20 * np.log10(np.sqrt((frames ** 2).mean(axis=1)) + 1e-6)
    room, loud = np.percentile(level, 5), np.percentile(level, 95)
    return level, level > max(room + 0.35 * (loud - room), loud - 30)


def _pitch(frames: np.ndarray) -> np.ndarray:
    # Hz for each frame, 0 where it is not voiced, by its likeness to itself.
    x = frames - frames.mean(axis=1, keepdims=True)
    spectrum = np.fft.rfft(x, 2 * FRAME)
    alike = np.fft.irfft(np.abs(spectrum) ** 2)[:, :FRAME]
    # A period later there is less of the frame left to compare.
    alike /= (alike[:, :1] + 1e-9) * (1 - np.arange(FRAME) / FRAME)
    low, high = int(RATE / PITCH_RANGE[1]), int(RATE / PITCH_RANGE[0])
    lag = alike[:, low:high].argmax(axis=1) + low
    sure = alike[np.arange(len(lag)), lag] > VOICED
    return np.where(sure, RATE / lag, 0.0)


def _runs(flags: np.ndarray) -> list[int]:
    # The lengths, in frames, of each run of True.
    edges = np.flatnonzero(np.diff(np.concatenate([[0], flags.astype(int), [0]])))
    return list(edges[1::2] - edges[::2])


def measure(wav_path: str, text: str, language: str) -> dict[str, float]:
    # The manner in numbers; empty if too little was spoken to tell.
    audio, rate = sf.read(wav_path, dtype="float32")
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    audio = resample(audio, rate, RATE)
    if len(audio) < FRAME:
        return {}
    frames = _frames(audio)
    level, speech = _speech(frames)
    spoken = np.flatnonzero(speech)
    if len(spoken) == 0:
        return {}
    # From the first word to the last: the silence around the prayer is not a pause in it.
    frames, level, speech = (a[spoken[0]:spoken[-1] + 1] for a in (frames, level, speech))
    secs = HOP / RATE
    pauses = [n * secs for n in _runs(~speech) if n * secs >= PAUSE_SECS]
    talking = len(speech) * secs - sum(pauses)
    if talking < LEAST_SPEECH_SECS:
        return {}

    pitch = _pitch(frames)
    voiced = speech & (pitch > 0)
    units = len(re.sub(r"[\s、。，．,.!?！？]", "", text)) if language == "ja" else len(text.split())
    found = {
        "pace": units / talking,
        "pauses": sum(pauses) / (len(speech) * secs),
        "long_pauses": float(sum(p >= LONG_PAUSE_SECS for p in pauses)),
        "voicing": float(voiced.sum() / speech.sum()),
    }
    if voiced.sum() * secs >= 2.0:
        at = np.flatnonzero(voiced)
        tones = 12 * np.log2(pitch[at] / np.median(pitch[at]))
        kept = np.abs(tones) < 9   # an octave mistaken is not a leap of the voice
        at, tones = at[kept], tones[kept]
        third = len(speech) / 3
        found["spread"] = float(np.std(tones))
        first, last = tones[at < third], tones[at >= 2 * third]
        if len(first) and len(last):
            found["pitch_drift"] = float(np.median(last) - np.median(first))
            found["swell"] = float(np.median(level[at[at >= 2 * third]]) - np.median(level[at[at < third]]))
    return found


def describe(wav_path: str, text: str, language: str) -> str:
    """
    The manner of the prayer in plain words, what stood out alone, for the Entity.
    Empty if it cannot be told: the Entity must then guess with nothing to go on.
    """
    try:
        found = measure(wav_path, text, language)
    except Exception as e:
        print(f"  [the manner of the prayer could not be heard — {type(e).__name__}: {e}]")
        return ""
    if not found:
        print("  [too little was spoken to tell its manner]")
        return ""
    print("  [the manner: " + ", ".join(f"{k} {v:.2f}" for k, v in found.items()) + "]")

    told = []
    slow, fast = PACE.get(language, PACE["en"])
    if found["pace"] < slow:
        told.append("slow, each word weighed")
    elif found["pace"] > fast:
        told.append("hurried, as if to have it over")
    for name, (low, below, high, above) in BOUNDS.items():
        value = found.get(name)
        if value is not None and value < low:
            told.append(below)
        elif value is not None and value > high:
            told.append(above)
    if found["long_pauses"] >= 2:
        told.append("more than once, a long silence before going on")
    return "; ".join(told) or "even and composed from first to last, a voice held in check"
