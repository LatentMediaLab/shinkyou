"""Local audio inference service for the Mac."""

from __future__ import annotations

import base64
import io
import os
import queue
import tempfile
import threading
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
import httpx
from pydantic import BaseModel
from starlette.background import BackgroundTask
from scipy.signal import resample_poly
from starlette.concurrency import run_in_threadpool

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(ROOT, ".env"))

PORT = int(os.getenv("LOCAL_AI_PORT", "8766"))
API_KEY = os.getenv("LOCAL_AI_KEY", "")
TTS_MODEL_ID = os.getenv(
    "LOCAL_TTS_MODEL", "mlx-community/Qwen3-TTS-12Hz-0.6B-Base-8bit"
)
REHEARSAL_MODEL_ID = os.getenv(
    "LOCAL_REHEARSAL_MODEL", "mlx-community/Qwen3-TTS-12Hz-0.6B-CustomVoice-8bit"
)
ASR_MODEL_ID = os.getenv("LOCAL_ASR_MODEL", "mlx-community/Qwen3-ASR-0.6B-8bit")
LOCAL_LLM_URL = os.getenv("LOCAL_LLM_URL", "http://127.0.0.1:11434").rstrip("/")
PLAYBACK_RATE = 24000
LANGUAGES = {"en": "English", "ja": "Japanese"}
REHEARSAL_SPEAKERS = {"en": "Ryan", "ja": "Ono_Anna"}
WARMUP_TEXT = {"en": "Yes.", "ja": "はい。"}
# Qwen3-TTS makes 12.5 speech codes a second, and its checkpoint allows 8192 of
# them: eleven minutes. Text that sends it looping (an echo's repetitions) held
# the one speech thread that long, and the Entity's next words waited behind it.
SPEECH_CODES_PER_SECOND = 12.5


def speech_code_cap(text: str, language: str) -> int:
    # Three times as long as the words take to say, and a little more.
    if language == "ja":
        said_secs = 0.2 * len("".join(text.split()))
    else:
        said_secs = 0.45 * len(text.split())
    return int((5.0 + 3.0 * said_secs) * SPEECH_CODES_PER_SECOND)

app = FastAPI()


@dataclass(frozen=True)
class VoiceReference:
    path: Path
    text: str


@dataclass
class SpeechLease:
    voice_id: str
    reference: VoiceReference
    released: bool = False


class VoiceUpload(BaseModel):
    audio_base64: str
    reference_text: str


class SpeechRequest(BaseModel):
    voice_id: str
    text: str
    language: str = "ja"


class WarmupRequest(BaseModel):
    language: str


class ChatRequest(BaseModel):
    model: str
    system: str
    messages: list[dict[str, str]]
    max_tokens: int
    think: bool | None = None


class LocalModels:
    def __init__(self) -> None:
        self.inference_lock = threading.Lock()
        self.voice_lock = threading.Lock()
        self.voices: dict[str, VoiceReference] = {}
        self.active_voice_uses: dict[str, int] = {}
        self.pending_voice_deletes: set[str] = set()
        self.temp_dir = tempfile.TemporaryDirectory(prefix="shinkyo-local-ai-")
        self.voice_dir = Path(self.temp_dir.name)
        self.tts = None
        self.rehearsal = None
        self.asr = None
        # MLX streams belong to the thread that made them: a speech generator
        # advanced chunk by chunk on whichever worker thread is free fails with
        # "There is no Stream(gpu, n) in current thread". So all speech work,
        # loading and warming included, runs on this one thread.
        self.tts_thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tts")

    def _on_tts_thread(self, fn, *args):
        return self.tts_thread.submit(fn, *args).result()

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
            defer_delete = bool(reference and self.active_voice_uses.get(voice_id, 0))
            if defer_delete:
                self.pending_voice_deletes.add(voice_id)
        if reference is None:
            raise KeyError(voice_id)
        if not defer_delete:
            reference.path.unlink(missing_ok=True)

    def clear_voices(self) -> None:
        with self.voice_lock:
            references = list(self.voices.items())
            self.voices.clear()
            to_delete = []
            for voice_id, reference in references:
                if self.active_voice_uses.get(voice_id, 0):
                    self.pending_voice_deletes.add(voice_id)
                else:
                    to_delete.append(reference.path)
        for path in to_delete:
            path.unlink(missing_ok=True)

    def _reserve_voice(self, voice_id: str) -> SpeechLease:
        with self.voice_lock:
            reference = self.voices.get(voice_id)
            if reference is None:
                raise KeyError(voice_id)
            self.active_voice_uses[voice_id] = self.active_voice_uses.get(voice_id, 0) + 1
            return SpeechLease(voice_id, reference)

    def release_speech_lease(self, lease: SpeechLease) -> None:
        path_to_delete = None
        with self.voice_lock:
            if lease.released:
                return
            lease.released = True
            active_uses = self.active_voice_uses[lease.voice_id] - 1
            if active_uses:
                self.active_voice_uses[lease.voice_id] = active_uses
            else:
                self.active_voice_uses.pop(lease.voice_id)
                if lease.voice_id in self.pending_voice_deletes:
                    self.pending_voice_deletes.remove(lease.voice_id)
                    path_to_delete = lease.reference.path
        if path_to_delete is not None:
            path_to_delete.unlink(missing_ok=True)

    def prepare_speech(self, voice_id: str, language: str) -> SpeechLease | None:
        return self._on_tts_thread(self._prepare_speech, voice_id, language)

    def _prepare_speech(self, voice_id: str, language: str) -> SpeechLease | None:
        if language not in LANGUAGES:
            raise ValueError(f"Unsupported language: {language}")
        with self.inference_lock:
            if voice_id == "rehearsal":
                self._load_rehearsal()
                return None
            lease = self._reserve_voice(voice_id)
            try:
                self._load_tts()
            except Exception:
                self.release_speech_lease(lease)
                raise
            return lease

    def prewarm_models(self, language: str) -> None:
        self._on_tts_thread(self._prewarm_models, language)

    def _prewarm_models(self, language: str) -> None:
        if language not in LANGUAGES:
            raise ValueError(f"Unsupported language: {language}")
        with self.inference_lock:
            rehearsal = self._load_rehearsal()
            generated = rehearsal.generate_custom_voice(
                text=WARMUP_TEXT[language],
                speaker=REHEARSAL_SPEAKERS[language],
                language=LANGUAGES[language],
                stream=True,
            )
            for result in generated:
                self._pcm_chunk(result.audio, result.sample_rate)
            self._load_tts()

    def prewarm_voice(self, voice_id: str, language: str) -> None:
        self._on_tts_thread(self._prewarm_voice, voice_id, language)

    def _prewarm_voice(self, voice_id: str, language: str) -> None:
        # Already on the speech thread: the private _prepare_speech, never the
        # public one, which would wait on this very thread.
        lease = self._prepare_speech(voice_id, language)
        if lease is None:
            raise ValueError("A cloned voice id is required")
        try:
            with self.inference_lock:
                model = self._load_tts()
                model_type = getattr(
                    getattr(model, "config", None), "model_type", None
                )
                if model_type == "chatterbox":
                    generated = model.generate(
                        text=WARMUP_TEXT[language],
                        ref_audio=str(lease.reference.path),
                        lang_code=language,
                        verbose=False,
                    )
                else:
                    generated = model.generate(
                        text=WARMUP_TEXT[language],
                        ref_audio=str(lease.reference.path),
                        ref_text=lease.reference.text,
                        lang_code=LANGUAGES[language],
                        stream=True,
                        streaming_interval=0.5,
                    )
                for result in generated:
                    self._pcm_chunk(result.audio, result.sample_rate)
        finally:
            self.release_speech_lease(lease)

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
        self,
        voice_id: str,
        text: str,
        language: str,
        lease: SpeechLease | None = None,
    ) -> Iterator[bytes]:
        # The speech, made whole on the speech thread and handed out here as it
        # comes, on whatever thread the response is drawn from. If the listener
        # leaves, the making stops at the next chunk.
        chunks: queue.Queue = queue.Queue()
        stop = threading.Event()
        end = object()

        def produce() -> None:
            generated = self._generate_speech(voice_id, text, language, lease)
            try:
                for chunk in generated:
                    if stop.is_set():
                        break
                    chunks.put(chunk)
            except BaseException as exc:
                chunks.put(exc)
            finally:
                generated.close()   # its lock and lease let go here, on this thread
                chunks.put(end)

        self.tts_thread.submit(produce)
        try:
            while (item := chunks.get()) is not end:
                if isinstance(item, BaseException):
                    raise item
                yield item
        finally:
            stop.set()

    def _generate_speech(
        self,
        voice_id: str,
        text: str,
        language: str,
        lease: SpeechLease | None = None,
    ) -> Iterator[bytes]:
        if language not in LANGUAGES:
            raise ValueError(f"Unsupported language: {language}")
        try:
            with self.inference_lock:
                if voice_id == "rehearsal":
                    model = self._load_rehearsal()
                    generated = model.generate_custom_voice(
                        text=text,
                        speaker=REHEARSAL_SPEAKERS[language],
                        language=LANGUAGES[language],
                        stream=True,
                        max_tokens=speech_code_cap(text, language),
                    )
                else:
                    if lease is None or lease.voice_id != voice_id:
                        raise KeyError(voice_id)
                    model = self._load_tts()
                    model_type = getattr(
                        getattr(model, "config", None), "model_type", None
                    )
                    if model_type == "chatterbox":
                        generated = model.generate(
                            text=text,
                            ref_audio=str(lease.reference.path),
                            lang_code=language,
                            verbose=False,
                        )
                    else:
                        generated = model.generate(
                            text=text,
                            ref_audio=str(lease.reference.path),
                            ref_text=lease.reference.text,
                            lang_code=LANGUAGES[language],
                            stream=True,
                            streaming_interval=0.5,
                            max_tokens=speech_code_cap(text, language),
                        )
                for result in generated:
                    yield self._pcm_chunk(result.audio, result.sample_rate)
        finally:
            if lease is not None:
                self.release_speech_lease(lease)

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


@app.post("/warmup")
def prewarm_models(request: WarmupRequest) -> dict:
    try:
        models.prewarm_models(request.language)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True}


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


# Ollama's num_predict holds the thinking and the answer together. The cut-in
# answer thinks 250 to 500 tokens; with 256 to spare, 3 in 8 were cut short (the
# answer empty, or broken off mid-sentence); with 512, none in 8.
THINK_ROOM = 512


def _ask_qwen(request: ChatRequest, thinking: bool) -> dict:
    # Ollama's whole reply; a 502 with Ollama's own reason if it fails.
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
                    "num_predict": request.max_tokens + (THINK_ROOM if thinking else 32),
                },
            },
            timeout=httpx.Timeout(180.0, connect=5.0),
        )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=502, detail=f"Local Qwen request failed: {exc}"
        ) from exc
    if response.is_error:
        # Ollama says why in its body (e.g. "prediction aborted, token repeat limit reached").
        try:
            reason = response.json().get("error") or response.text
        except ValueError:
            reason = response.text
        raise HTTPException(
            status_code=502,
            detail=f"Local Qwen request failed ({response.status_code}): {reason[:300]}",
        )
    reply = response.json()
    message = reply.get("message")
    if not isinstance(message, dict) or not isinstance(message.get("content"), str):
        raise HTTPException(status_code=502, detail="Local Qwen returned no message content")
    return reply


@app.post("/chat")
def chat(request: ChatRequest) -> dict:
    thinking = request.think if request.think is not None else request.max_tokens > 100
    reply = _ask_qwen(request, thinking)
    if thinking and reply.get("done_reason") == "length":
        # The thinking ran on into the answer's room and cut it short: asked again
        # without it, the answer is whole, and quick.
        print("  [the thought ran long and cut the answer short: asked again without it]")
        reply = _ask_qwen(request, False)
    return {"text": reply["message"]["content"],
            "truncated": reply.get("done_reason") == "length"}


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


@app.post("/voices/{voice_id}/warmup")
def prewarm_voice(voice_id: str, request: WarmupRequest) -> dict:
    try:
        models.prewarm_voice(voice_id, request.language)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="voice not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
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
        lease = models.prepare_speech(request.voice_id, request.language)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="voice not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return StreamingResponse(
        models.speech(request.voice_id, request.text, request.language, lease),
        media_type="application/octet-stream",
        headers={"X-Sample-Rate": str(PLAYBACK_RATE)},
        background=BackgroundTask(models.release_speech_lease, lease) if lease else None,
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
    uvicorn.run("local_models:app", host="0.0.0.0", port=PORT)
