"""HTTP client for the Mac-hosted local audio models."""

from __future__ import annotations

import base64
import os
from collections.abc import Iterator

import httpx


class LocalAIClient:
    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        http: httpx.Client | None = None,
    ) -> None:
        self.base_url = (base_url or os.getenv("LOCAL_AI_URL", "")).rstrip("/")
        self.api_key = api_key if api_key is not None else os.getenv("LOCAL_AI_KEY", "")
        if not self.base_url:
            raise RuntimeError("LOCAL_AI_URL is not set — see .env")
        if not self.api_key:
            raise RuntimeError("LOCAL_AI_KEY is not set — see .env")
        self.http = http or httpx.Client(
            timeout=httpx.Timeout(180.0, connect=5.0)
        )

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"}

    def health(self) -> dict:
        response = self.http.get(f"{self.base_url}/health", headers=self.headers)
        response.raise_for_status()
        return response.json()

    def prewarm_models(self, language: str) -> None:
        response = self.http.post(
            f"{self.base_url}/warmup",
            headers=self.headers,
            json={"language": language},
        )
        response.raise_for_status()

    def prewarm_voice(self, voice_id: str, language: str) -> None:
        response = self.http.post(
            f"{self.base_url}/voices/{voice_id}/warmup",
            headers=self.headers,
            json={"language": language},
        )
        response.raise_for_status()

    def upload_voice(self, audio: bytes, reference_text: str) -> str:
        response = self.http.post(
            f"{self.base_url}/voices",
            headers=self.headers,
            json={
                "audio_base64": base64.b64encode(audio).decode("ascii"),
                "reference_text": reference_text,
            },
        )
        response.raise_for_status()
        voice_id = response.json().get("voice_id")
        if not isinstance(voice_id, str) or not voice_id:
            raise RuntimeError("Local audio server returned no voice id")
        return voice_id

    def speak(
        self, voice_id: str, text: str, language: str
    ) -> Iterator[bytes]:
        with self.http.stream(
            "POST",
            f"{self.base_url}/speech",
            headers=self.headers,
            json={"voice_id": voice_id, "text": text, "language": language},
        ) as response:
            response.raise_for_status()
            sample_rate = response.headers.get("X-Sample-Rate")
            if sample_rate != "24000":
                raise RuntimeError(
                    f"Local audio server returned unexpected sample rate: {sample_rate}"
                )
            yield from response.iter_bytes()

    def delete_voice(self, voice_id: str) -> None:
        response = self.http.delete(
            f"{self.base_url}/voices/{voice_id}", headers=self.headers
        )
        response.raise_for_status()

    def clear_voices(self) -> None:
        response = self.http.delete(
            f"{self.base_url}/voices", headers=self.headers
        )
        response.raise_for_status()

    def transcribe(self, audio: bytes, language: str | None = None) -> str:
        response = self.http.post(
            f"{self.base_url}/transcribe",
            headers=self.headers,
            params={"language": language or "auto"},
            content=audio,
        )
        response.raise_for_status()
        text = response.json().get("text")
        if not isinstance(text, str):
            raise RuntimeError("Local ASR returned no transcript")
        return text.strip()
