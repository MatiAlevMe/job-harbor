"""Ollama provider for local, offline fallback."""

from __future__ import annotations

import os
from typing import Optional

import requests

from ..resilience import HttpClient, ResilienceError
from .base import LLMProvider, LLMResult, ProviderParseError, parse_json_response


class OllamaProvider(LLMProvider):
    name = "ollama"

    def __init__(
        self,
        models: list[str],
        *,
        base_url: Optional[str] = None,
        http: Optional[HttpClient] = None,
    ):
        super().__init__(models)
        self.base_url = (
            base_url
            or os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
        ).rstrip("/")
        self._owns_http = http is None
        self.http = http or HttpClient(
            timeout=60.0,
            rate_limits={
                "localhost:11434": 0.0,
                "127.0.0.1:11434": 0.0,
            },
        )
        self._available: Optional[bool] = None

    def available(self) -> bool:
        if self._available is not None:
            return self._available
        try:
            response = requests.get(f"{self.base_url}/api/tags", timeout=1.5)
            self._available = response.ok
        except requests.RequestException:
            self._available = False
        return self._available

    def evaluate(self, prompt: str, model: str) -> LLMResult:
        if not self.available():
            raise ResilienceError("Ollama no está disponible", retryable=False)

        url = f"{self.base_url}/api/generate"
        payload = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "format": "json",
        }
        data = self.http.post_json(url, payload)
        content = data.get("response", "") if isinstance(data, dict) else ""
        if not content:
            raise ProviderParseError("Ollama devolvió una respuesta vacía")
        return parse_json_response(content, provider=self.name, model=model)

    def close(self) -> None:
        if self._owns_http:
            self.http.close()
