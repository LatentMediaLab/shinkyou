"""
The borrowed voice. The Entity has no voice of its own: it takes the seeker's,
learned from their prayer, speaks in it, and gives it back when they leave.
"""

from __future__ import annotations

from collections.abc import Iterator

from sound.audio import trim_reference_silence
from shared.local_clients import LocalAIClient

VoiceClient = LocalAIClient
# The stock voice (Qwen3-TTS CustomVoice) of the button rehearsal, before the Entity appears.
REHEARSAL_VOICE_ID = "rehearsal"


def make_client() -> LocalAIClient:
    return LocalAIClient()


def borrow_voice(client: LocalAIClient, prayer_wav: str, prayer_text: str) -> str:
    # The seeker's voice, learned from their prayer. Returns its id.
    print("  [The voice is being borrowed...]")
    with open(prayer_wav, "rb") as f:
        audio = f.read()
    voice_id = client.upload_voice(trim_reference_silence(audio), prayer_text)
    print("  [The voice is borrowed locally.]")
    return voice_id


def speak(
    client: LocalAIClient,
    voice_id: str,
    text: str,
    language: str = "ja",
) -> Iterator[bytes]:
    # text in the borrowed voice, as raw PCM, flowing as it is made.
    yield from client.speak(voice_id, text, language)


def release_voice(client: LocalAIClient, voice_id: str) -> None:
    # The voice is given back: deleted.
    try:
        client.delete_voice(voice_id)
        print("  [The local voice is returned.]")
    except Exception as e:
        print(f"  [the voice could not be returned ({voice_id}): {e}]")


def release_lingering_voices(client: LocalAIClient) -> None:
    # Voices a crash or a power cut kept from being returned. Called at waking,
    # when no ritual holds any of them.
    try:
        client.clear_voices()
    except Exception as e:
        print(f"  [lingering local voices could not be cleared: {type(e).__name__}: {e}]")
