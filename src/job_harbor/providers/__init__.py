"""LLM provider chain construction."""

from __future__ import annotations

import os
from typing import Optional

from ..resilience import env_int
from .base import (
    LLMProvider,
    LLMResult,
    ProviderParseError,
    parse_json_response,
)
from .chain import ChainStats, LLMChain
from .gemini import GeminiProvider
from .ollama import OllamaProvider
from .opencode_go import OpenCodeGoProvider
from .openai_compatible import OpenAICompatibleProvider

DEFAULT_GEMINI_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
]
DEFAULT_OPENCODE_MODELS = [
    "mimo-v2.6-flash",
]
DEFAULT_OPENAI_MODELS = [
    "openai/gpt-oss-120b",
]
DEFAULT_OLLAMA_MODELS = ["phi4-mini"]


def _split_env(name: str) -> list[str]:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return []
    return [item.strip() for item in raw.split(",") if item.strip()]


def _gemini_models() -> list[str]:
    models = _split_env("GEMINI_MODELS")
    if models:
        return models
    single = os.environ.get("GEMINI_MODEL", "").strip()
    if single:
        return [single]
    return list(DEFAULT_GEMINI_MODELS)


def _openai_models() -> list[str]:
    return _split_env("OPENAI_COMPATIBLE_MODELS") or list(DEFAULT_OPENAI_MODELS)


def _opencode_models() -> list[str]:
    return _split_env("OPENCODE_GO_MODELS") or list(DEFAULT_OPENCODE_MODELS)


def _ollama_models() -> list[str]:
    return _split_env("OLLAMA_MODEL") or list(DEFAULT_OLLAMA_MODELS)


def build_chain(
    backend: str = "auto", *, session_id: Optional[str] = None
) -> LLMChain:
    mode = (backend or "auto").strip().lower()
    providers: list[LLMProvider] = []

    if mode in {"auto", "gemini"}:
        providers.append(GeminiProvider(_gemini_models()))
    if mode in {"auto", "openai"}:
        providers.append(OpenAICompatibleProvider(_openai_models()))
    if mode in {"auto", "opencode"}:
        providers.append(
            OpenCodeGoProvider(_opencode_models(), session_id=session_id)
        )
    if mode in {"auto", "ollama"}:
        providers.append(OllamaProvider(_ollama_models()))

    if mode == "none":
        return LLMChain([])
    if not providers:
        raise ValueError(
            "Backend LLM desconocido. Usa auto, gemini, openai, opencode, ollama o none."
        )

    return LLMChain(providers, max_calls=env_int("LLM_MAX_CALLS", 60))


__all__ = [
    "ChainStats",
    "LLMChain",
    "LLMProvider",
    "LLMResult",
    "ProviderParseError",
    "parse_json_response",
    "GeminiProvider",
    "OpenCodeGoProvider",
    "OpenAICompatibleProvider",
    "OllamaProvider",
    "build_chain",
]
