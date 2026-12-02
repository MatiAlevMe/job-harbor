"""OpenCode Go provider (OpenAI-compatible endpoint)."""

from __future__ import annotations

import os
import uuid
from typing import Optional

from ..resilience import (
    DEFAULT_USER_AGENT,
    HttpClient,
    ResilienceError,
    env_float,
    env_int,
)
from .base import LLMProvider, LLMResult, ProviderParseError, parse_json_response


class OpenCodeGoProvider(LLMProvider):
    name = "opencode"

    def __init__(
        self,
        models: list[str],
        *,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        session_id: Optional[str] = None,
        http: Optional[HttpClient] = None,
        user_agent: str = DEFAULT_USER_AGENT,
    ):
        super().__init__(models)
        self.api_key = (
            api_key
            if api_key is not None
            else os.environ.get("OPENCODE_API_KEY", "")
        )
        self.base_url = (
            base_url
            or os.environ.get(
                "OPENCODE_GO_BASE_URL", "https://opencode.ai/inference/go"
            )
        ).rstrip("/")
        self.session_id = session_id or f"ses_jobharbor_{uuid.uuid4().hex[:12]}"
        self._owns_http = http is None
        self.http = http or HttpClient(
            user_agent=user_agent,
            rate_limits={"opencode.ai": 1.0},
            timeout=env_float("OPENCODE_TIMEOUT_SECONDS", 30.0),
            retry_attempts=env_int("OPENCODE_RETRY_ATTEMPTS", 2),
        )

    def available(self) -> bool:
        return bool(self.api_key)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "x-opencode-session": self.session_id,
        }

    def evaluate(self, prompt: str, model: str) -> LLMResult:
        if not self.available():
            raise ResilienceError("OpenCode Go no configurado", retryable=False)

        url = f"{self.base_url}/openai/v1/chat/completions"
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
        }

        try:
            data = self.http.post_json(url, payload, headers=self._headers())
        except ResilienceError as exc:
            # Some models reject response_format; retry once without it.
            if exc.status == 400:
                payload.pop("response_format", None)
                data = self.http.post_json(url, payload, headers=self._headers())
            else:
                raise

        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderParseError(
                f"respuesta inesperada de OpenCode: {str(data)[:200]}"
            ) from exc

        return parse_json_response(content, provider=self.name, model=model)

    def usage(self) -> dict:
        """Return the Go usage meters for the current key."""
        if not self.available():
            return {}
        return self.http.get_json(
            f"{self.base_url}/v1/usage", headers=self._headers()
        )

    def close(self) -> None:
        if self._owns_http:
            self.http.close()
