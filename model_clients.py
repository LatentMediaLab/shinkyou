"""Clients for local language models used by the ritual and its echo."""

from __future__ import annotations

import os
from typing import Any

import httpx


class QwenChatClient:
    """A client for Qwen served behind the authenticated local audio host."""

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        http: httpx.Client | None = None,
    ) -> None:
        self.base_url = (base_url or os.getenv("LOCAL_AI_URL", "")).rstrip("/")
        self.model = model or os.getenv("LOCAL_LLM_MODEL", "qwen3:14b")
        if not self.base_url:
            raise RuntimeError("LOCAL_AI_URL is not set — see .env")
        self.api_key = os.getenv("LOCAL_AI_KEY", "")
        if not self.api_key:
            raise RuntimeError("LOCAL_AI_KEY is not set — see .env")
        self.http = http or httpx.Client(
            timeout=httpx.Timeout(180.0, connect=5.0)
        )

    def generate(
        self,
        system: str,
        history: list[dict[str, Any]],
        max_tokens: int,
        think: bool | None = None,
    ) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "system": system,
            "messages": history,
            "max_tokens": max_tokens,
        }
        if think is not None:
            payload["think"] = think
        response = self.http.post(
            f"{self.base_url}/chat",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json=payload,
        )
        if response.is_error:
            # The server's detail says why (Ollama's own reason, if it gave one).
            try:
                detail = response.json().get("detail") or response.text
            except ValueError:
                detail = response.text
            raise httpx.HTTPStatusError(
                f"Local Qwen {response.status_code}: {str(detail)[:300]}",
                request=response.request,
                response=response,
            )
        text = response.json().get("text")
        if not isinstance(text, str):
            raise RuntimeError("Local Qwen returned no text")
        return text

    def health(self) -> dict[str, Any]:
        response = self.http.get(
            f"{self.base_url}/llm/health",
            headers={"Authorization": f"Bearer {self.api_key}"},
            params={"model": self.model},
        )
        response.raise_for_status()
        return response.json()
