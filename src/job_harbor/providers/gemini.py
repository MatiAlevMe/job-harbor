"""Gemini provider using the free-tier Google GenAI SDK."""

from __future__ import annotations

import os
import re
import time
from typing import Callable, Optional

from ..resilience import (
    ResilienceError,
    env_float,
    get_rate_limiter,
    retry_call,
)
from .base import LLMProvider, LLMResult, parse_json_response

try:
    from google import genai
    from google.genai import types as genai_types

    HAS_GEMINI = True
except ImportError:  # pragma: no cover - exercised only without the optional dep
    genai = None
    genai_types = None
    HAS_GEMINI = False


def _classify_gemini_error(exc: Exception) -> ResilienceError:
    message = str(exc)
    lower = message.lower()
    retry_after = None
    match = re.search(r"retry in ([\d.]+)s", message)
    if match:
        retry_after = float(match.group(1))

    if "429" in message or "resource_exhausted" in lower or "quota" in lower:
        return ResilienceError(
            message, retryable=True, status=429, retry_after=retry_after
        )
    if any(
        token in lower
        for token in ("500", "502", "503", "504", "internal", "unavailable", "deadline")
    ):
        return ResilienceError(
            message, retryable=True, status=503, retry_after=retry_after
        )
    if any(
        token in lower
        for token in ("400", "401", "403", "404", "invalid argument", "permission")
    ):
        return ResilienceError(message, retryable=False, status=400)
    return ResilienceError(message, retryable=False)


class GeminiProvider(LLMProvider):
    name = "gemini"

    def __init__(
        self,
        models: list[str],
        *,
        api_key: Optional[str] = None,
        client=None,
        rate_limiter=None,
        retry_attempts: int = 5,
        sleep: Callable[[float], None] = time.sleep,
    ):
        super().__init__(models)
        self.api_key = (
            api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "")
        )
        self._client = client
        self._limiter = rate_limiter or get_rate_limiter(
            "gemini", env_float("JOB_HARBOR_GEMINI_RATE_SECONDS", 6.5)
        )
        self.retry_attempts = max(1, retry_attempts)
        self._sleep = sleep

    def available(self) -> bool:
        if self._client is not None:
            return True
        return bool(HAS_GEMINI and self.api_key)

    def _get_client(self):
        if self._client is None:
            if not HAS_GEMINI:
                raise ResilienceError(
                    "google-genai no está instalado", retryable=False
                )
            self._client = genai.Client(api_key=self.api_key)
        return self._client

    def evaluate(self, prompt: str, model: str) -> LLMResult:
        if not self.available():
            raise ResilienceError("Gemini no configurado", retryable=False)

        config = None
        if genai_types is not None:
            config = genai_types.GenerateContentConfig(
                responseMimeType="application/json",
                temperature=0.1,
            )

        def call():
            self._limiter.acquire()
            try:
                client = self._get_client()
                if config is not None:
                    try:
                        return client.models.generate_content(
                            model=model, contents=prompt, config=config
                        )
                    except Exception as exc:  # noqa: BLE001 - JSON mode fallback
                        message = str(exc).lower()
                        json_config_error = any(
                            token in message
                            for token in (
                                "response_mime_type",
                                "response mime",
                                "responsemimetype",
                                "response schema",
                                "response_schema",
                                "json mode",
                                "json_mode",
                            )
                        )
                        if not json_config_error:
                            raise
                        return client.models.generate_content(
                            model=model, contents=prompt
                        )
                return client.models.generate_content(model=model, contents=prompt)
            except ResilienceError:
                raise
            except Exception as exc:  # noqa: BLE001 - provider SDK errors
                raise _classify_gemini_error(exc) from exc

        response = retry_call(
            call,
            attempts=self.retry_attempts,
            sleep=self._sleep,
        )
        text = getattr(response, "text", "") or ""
        return parse_json_response(text, provider=self.name, model=model)
