"""Focused tests for the authenticated local Qwen client."""

from __future__ import annotations

import json
import os
import sys
import unittest
from unittest.mock import patch

import httpx

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from shared.local_clients import QwenChatClient
from shared.local_clients import LocalAIClient


class LocalBackendTests(unittest.TestCase):
    def test_tts_prewarm_requests_use_authenticated_local_endpoints(self) -> None:
        requests: list[httpx.Request] = []

        def respond(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200, json={"ok": True})

        http = httpx.Client(transport=httpx.MockTransport(respond))
        self.addCleanup(http.close)
        with patch.dict(
            os.environ,
            {"LOCAL_AI_URL": "http://mac.local:8766", "LOCAL_AI_KEY": "test-key"},
        ):
            client = LocalAIClient(http=http)

        client.prewarm_models("ja")
        client.prewarm_voice("voice-123", "ja")

        self.assertEqual(
            [request.url.path for request in requests],
            ["/warmup", "/voices/voice-123/warmup"],
        )
        self.assertTrue(
            all(request.headers["Authorization"] == "Bearer test-key" for request in requests)
        )
        self.assertEqual(
            [json.loads(request.read()) for request in requests],
            [{"language": "ja"}, {"language": "ja"}],
        )

    def test_qwen_client_uses_authenticated_local_chat_endpoint(self) -> None:
        requests: list[httpx.Request] = []

        def respond(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200, json={"text": "The answer"})

        http = httpx.Client(transport=httpx.MockTransport(respond))
        self.addCleanup(http.close)
        with patch.dict(
            os.environ,
            {"LOCAL_AI_URL": "http://mac.local:8766", "LOCAL_AI_KEY": "test-key"},
        ):
            client = QwenChatClient(http=http)

        result = client.generate(
            "system prompt", [{"role": "user", "content": "question"}], 120
        )

        self.assertEqual(result, "The answer")
        request = requests[0]
        self.assertEqual(str(request.url), "http://mac.local:8766/chat")
        self.assertEqual(request.headers["Authorization"], "Bearer test-key")
        self.assertEqual(
            json.loads(request.read()),
            {
                "model": "qwen3:14b",
                "system": "system prompt",
                "messages": [{"role": "user", "content": "question"}],
                "max_tokens": 120,
            },
        )

    def test_qwen_health_checks_ollama_model_through_local_service(self) -> None:
        requests: list[httpx.Request] = []

        def respond(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(200, json={"ok": True, "model": "qwen3:14b"})

        http = httpx.Client(transport=httpx.MockTransport(respond))
        self.addCleanup(http.close)
        with patch.dict(
            os.environ,
            {"LOCAL_AI_URL": "http://mac.local:8766", "LOCAL_AI_KEY": "test-key"},
        ):
            client = QwenChatClient(http=http)

        self.assertEqual(client.health(), {"ok": True, "model": "qwen3:14b"})
        request = requests[0]
        self.assertEqual(request.url.path, "/llm/health")
        self.assertEqual(request.url.params["model"], "qwen3:14b")
        self.assertEqual(request.headers["Authorization"], "Bearer test-key")


if __name__ == "__main__":
    unittest.main()
