"""Local Qwen audio inference service for the Mac."""

from __future__ import annotations

import base64
import io
import os
import tempfile
import threading
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
import httpx
from pydantic import BaseModel
from scipy.signal import resample_poly
from starlette.concurrency import run_in_threadpool

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(ROOT, ".env"))

PORT = int(os.getenv("LOCAL_AI_PORT", "8766"))
API_KEY = os.getenv("LOCAL_AI_KEY", "")
TTS_MODEL_ID = os.getenv(
    "LOCAL_TTS_MODEL", "mlx-community/Qwen3-TTS-12Hz-1.7B-Base-bf16"
)
REHEARSAL_MODEL_ID = os.getenv(
    "LOCAL_REHEARSAL_MODEL", "mlx-community/Qwen3-TTS-12Hz-0.6B-CustomVoice-8bit"
)
ASR_MODEL_ID = os.getenv("LOCAL_ASR_MODEL", "mlx-community/Qwen3-ASR-0.6B-8bit")
LOCAL_LLM_URL = os.getenv("LOCAL_LLM_URL", "http://127.0.0.1:11434").rstrip("/")
PLAYBACK_RATE = 24000
LANGUAGES = {"en": "English", "ja": "Japanese"}
REHEARSAL_SPEAKERS = {"en": "Ryan", "ja": "Ono_Anna"}

app = FastAPI()


@dataclass(frozen=True)
class VoiceReference:
    path: Path
    text: str


class VoiceUpload(BaseModel):
    audio_base64: str
    reference_text: str


class SpeechRequest(BaseModel):
    voice_id: str
    text: str
    language: str = "ja"


class ChatRequest(BaseModel):
    model: str
    system: str
    messages: list[dict[str, str]]
    max_tokens: int


class LocalModels:
    def __init__(self) -> None:
        self.inference_lock = threading.Lock()
        self.voice_lock = threading.Lock()
        self.voices: dict[str, VoiceReference] = {}
        self.temp_dir = tempfile.TemporaryDirectory(prefix="shinkyo-local-ai-")
        self.voice_dir = Path(self.temp_dir.name)
        self.tts = None
        self.rehearsal = None
        self.asr = None

    def _load_tts(self):
        if self.tts is None:
            from mlx_audio.tts.utils import load_model

            self.tts = load_model(TTS_MODEL_ID)
        return self.tts

    def _load_rehearsal(self):
        if self.rehearsal is None:
            from mlx_audio.tts.utils import load_model

            self.rehearsal = load_model(REHEARSAL_MODEL_ID)
        return self.rehearsal

    def _load_asr(self):
        if self.asr is None:
            from mlx_audio.stt.utils import load_model

            self.asr = load_model(ASR_MODEL_ID)
        return self.asr

    def add_voice(self, audio: bytes, reference_text: str) -> str:
        if not audio or not reference_text.strip():
            raise ValueError("A non-empty prayer recording and transcript are required")
        voice_id = uuid.uuid4().hex
        path = self.voice_dir / f"{voice_id}.wav"
        path.write_bytes(audio)
        with self.voice_lock:
            self.voices[voice_id] = VoiceReference(path, reference_text.strip())
        return voice_id

    def delete_voice(self, voice_id: str) -> None:
        with self.voice_lock:
            reference = self.voices.pop(voice_id, None)
        if reference is None:
            raise KeyError(voice_id)
        reference.path.unlink(missing_ok=True)

    def clear_voices(self) -> None:
        with self.voice_lock:
            references = list(self.voices.values())
            self.voices.clear()
        for reference in references:
            reference.path.unlink(missing_ok=True)

    def prepare_speech(self, voice_id: str, language: str) -> None:
        if language not in LANGUAGES:
            raise ValueError(f"Unsupported language: {language}")
        with self.inference_lock:
            if voice_id == "rehearsal":
                self._load_rehearsal()
                return
            with self.voice_lock:
                exists = voice_id in self.voices
            if not exists:
                raise KeyError(voice_id)
            self._load_tts()

    @staticmethod
    def _pcm_chunk(audio: object, sample_rate: int) -> bytes:
        samples = np.asarray(audio, dtype=np.float32).reshape(-1)
        if sample_rate != PLAYBACK_RATE:
            divisor = np.gcd(sample_rate, PLAYBACK_RATE)
            samples = resample_poly(
                samples, PLAYBACK_RATE // divisor, sample_rate // divisor
            ).astype(np.float32)
        return (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()

    def speech(
        self, voice_id: str, text: str, language: str
    ) -> Iterator[bytes]:
        if language not in LANGUAGES:
            raise ValueError(f"Unsupported language: {language}")
        with self.inference_lock:
            if voice_id == "rehearsal":
                model = self._load_rehearsal()
                generated = model.generate_custom_voice(
                    text=text,
                    speaker=REHEARSAL_SPEAKERS[language],
                    language=LANGUAGES[language],
                )
            else:
                with self.voice_lock:
                    reference = self.voices.get(voice_id)
                if reference is None:
                    raise KeyError(voice_id)
                model = self._load_tts()
                generated = model.generate(
                    text=text,
                    ref_audio=str(reference.path),
                    ref_text=reference.text,
                    lang_code=LANGUAGES[language],
                )
            for result in generated:
                yield self._pcm_chunk(result.audio, result.sample_rate)

    def transcribe(self, wav_bytes: bytes, language: str) -> str:
        if language not in ("auto", *LANGUAGES):
            raise ValueError(f"Unsupported language: {language}")
        samples, sample_rate = sf.read(io.BytesIO(wav_bytes), dtype="float32")
        if samples.ndim > 1:
            samples = samples.mean(axis=1)
        if len(samples) == 0:
            return ""
        if sample_rate != 16000:
            divisor = np.gcd(sample_rate, 16000)
            samples = resample_poly(
                samples, 16000 // divisor, sample_rate // divisor
            ).astype(np.float32)

        import mlx.core as mx
        from mlx_audio.stt.generate import generate_transcription

        model = self._load_asr()
        with tempfile.TemporaryDirectory(prefix="shinkyo-transcript-") as directory:
            result = generate_transcription(
                model=model,
                audio=mx.array(samples),
                output_path=str(Path(directory) / "transcript"),
                format="txt",
                verbose=False,
                language=None if language == "auto" else language,
            )
        return result.text.strip()


models = LocalModels()


@app.middleware("http")
async def require_local_key(request: Request, call_next):
    if not API_KEY:
        return JSONResponse({"error": "LOCAL_AI_KEY is not set"}, status_code=503)
    if request.headers.get("Authorization") != f"Bearer {API_KEY}":
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    return await call_next(request)


@app.get("/health")
def health() -> dict:
    return {"ok": True, "models_loaded": {
        "tts": models.tts is not None,
        "rehearsal": models.rehearsal is not None,
        "asr": models.asr is not None,
    }}


@app.get("/llm/health")
def llm_health(model: str) -> dict:
    try:
        response = httpx.get(
            f"{LOCAL_LLM_URL}/api/tags",
            timeout=httpx.Timeout(10.0, connect=5.0),
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502, detail=f"Local Ollama request failed: {exc}"
        ) from exc
    available = {
        item.get("name")
        for item in response.json().get("models", [])
        if isinstance(item, dict)
    }
    if model not in available:
        raise HTTPException(
            status_code=503,
            detail=f"Model {model!r} is not installed; run `ollama pull {model}`",
        )
    return {"ok": True, "model": model}


@app.post("/chat")
def chat(request: ChatRequest) -> dict:
    thinking = request.max_tokens > 100
    try:
        response = httpx.post(
            f"{LOCAL_LLM_URL}/api/chat",
            json={
                "model": request.model,
                "messages": [
                    {"role": "system", "content": request.system},
                    *request.messages,
                ],
                "stream": False,
                "think": "low" if thinking else False,
                "options": {
                    "num_predict": request.max_tokens + (256 if thinking else 32),
                },
            },
            timeout=httpx.Timeout(180.0, connect=5.0),
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502, detail=f"Local Qwen request failed: {exc}"
        ) from exc
    message = response.json().get("message")
    if not isinstance(message, dict) or not isinstance(message.get("content"), str):
        raise HTTPException(status_code=502, detail="Local Qwen returned no message content")
    return {"text": message["content"]}


@app.post("/voices")
def upload_voice(upload: VoiceUpload) -> dict:
    try:
        audio = base64.b64decode(upload.audio_base64, validate=True)
        sf.info(io.BytesIO(audio))
        return {"voice_id": models.add_voice(audio, upload.reference_text)}
    except (ValueError, OSError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/voices")
def clear_voices() -> dict:
    models.clear_voices()
    return {"ok": True}


@app.delete("/voices/{voice_id}")
def delete_voice(voice_id: str) -> dict:
    try:
        models.delete_voice(voice_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="voice not found") from exc
    return {"ok": True}


@app.post("/speech")
def speech(request: SpeechRequest) -> StreamingResponse:
    try:
        models.prepare_speech(request.voice_id, request.language)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="voice not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return StreamingResponse(
        models.speech(request.voice_id, request.text, request.language),
        media_type="application/octet-stream",
        headers={"X-Sample-Rate": str(PLAYBACK_RATE)},
    )


@app.post("/transcribe")
async def transcribe(request: Request, language: str = "auto") -> dict:
    wav_bytes = await request.body()
    if not wav_bytes:
        raise HTTPException(status_code=400, detail="empty audio")
    try:
        text = await run_in_threadpool(models.transcribe, wav_bytes, language)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"text": text}


if __name__ == "__main__":
    import uvicorn

    if not API_KEY:
        raise RuntimeError("LOCAL_AI_KEY is required to start the local model server")
    uvicorn.run("local_ai_server:app", host="0.0.0.0", port=PORT)
