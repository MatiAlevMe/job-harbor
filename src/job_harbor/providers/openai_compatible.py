"""Generic OpenAI-compatible provider.

Works with any service that exposes ``POST {base_url}{path}`` with the OpenAI
chat schema and a Bearer token, for example Groq. The provider is skipped when
the key or the base URL is missing, so a repo can enable it by adding secrets.
"""

from __future__ import annotations

import os
from typing import Optional
from urllib.parse import urlparse

from ..resilience import (
    DEFAULT_USER_AGENT,
    HttpClient,
    ResilienceError,
    env_float,
    env_int,
)
from .base import LLMProvider, LLMResult, ProviderParseError, parse_json_response


class OpenAICompatibleProvider(LLMProvider):
    name = "openai"

    def __init__(
        self,
        models: list[str],
        *,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        path: Optional[str] = None,
        http: Optional[HttpClient] = None,
        user_agent: str = DEFAULT_USER_AGENT,
    ):
        super().__init__(models)
        self.api_key = (
            api_key
            if api_key is not None
            else os.environ.get("OPENAI_COMPATIBLE_API_KEY", "")
        )
        self.base_url = (
            base_url
            if base_url is not None
            else os.environ.get("OPENAI_COMPATIBLE_BASE_URL", "")
        ).rstrip("/")
        raw_path = (
            path
            if path is not None
            else os.environ.get("OPENAI_COMPATIBLE_PATH", "/chat/completions")
        )
        self.path = raw_path if raw_path.startswith("/") else f"/{raw_path}"

        host = urlparse(self.base_url).netloc.lower() or "openai-compatible"
        self._owns_http = http is None
        self.http = http or HttpClient(
            user_agent=user_agent,
            rate_limits={
                host: env_float("OPENAI_COMPATIBLE_RATE_SECONDS", 20.0)
            },
            timeout=env_float("OPENAI_COMPATIBLE_TIMEOUT_SECONDS", 60.0),
            retry_attempts=env_int("OPENAI_COMPATIBLE_RETRY_ATTEMPTS", 2),
        )

    def available(self) -> bool:
        return bool(self.api_key and self.base_url)

    def evaluate(self, prompt: str, model: str) -> LLMResult:
        if not self.available():
            raise ResilienceError(
                "OpenAI-compatible no configurado", retryable=False
            )

        url = f"{self.base_url}{self.path}"
        headers = {"Authorization": f"Bearer {self.api_key}"}
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
        }

        try:
            data = self.http.post_json(url, payload, headers=headers)
        except ResilienceError as exc:
            # Some models reject response_format; retry once without it.
            if exc.status == 400:
                payload.pop("response_format", None)
                data = self.http.post_json(url, payload, headers=headers)
            else:
                raise

        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderParseError(
                f"respuesta inesperada de OpenAI-compatible: {str(data)[:200]}"
            ) from exc

        return parse_json_response(content, provider=self.name, model=model)

    def close(self) -> None:
        if self._owns_http:
            self.http.close()
