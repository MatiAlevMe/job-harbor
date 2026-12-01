"""Shared types for LLM providers."""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field


class ProviderParseError(Exception):
    """The provider answered, but the payload is not a valid evaluation."""


@dataclass
class LLMResult:
    score: float
    reason: str
    skills_match: list[str] = field(default_factory=list)
    skills_gap: list[str] = field(default_factory=list)
    model: str = ""
    provider: str = ""
    raw: str = ""


class LLMProvider(ABC):
    name = "base"

    def __init__(self, models: list[str]):
        self.models = [model.strip() for model in models if model and model.strip()]

    @abstractmethod
    def available(self) -> bool:
        """Whether the provider has enough configuration to be called."""

    @abstractmethod
    def evaluate(self, prompt: str, model: str) -> LLMResult:
        """Evaluate one prompt with one model."""

    def close(self) -> None:
        """Release provider resources."""


def _as_string_list(value) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def parse_json_response(text: str, *, provider: str, model: str) -> LLMResult:
    """Parse the model output into an ``LLMResult``.

    Models occasionally wrap JSON in markdown fences or add a short prefix.
    The parser is tolerant about the envelope but strict about the score.
    """
    raw = (text or "").strip()
    if not raw:
        raise ProviderParseError("respuesta vacía")

    cleaned = raw.replace("```json", "").replace("```", "").strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ProviderParseError("la respuesta no contiene un objeto JSON")
    cleaned = cleaned[start : end + 1]

    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ProviderParseError(f"JSON inválido: {exc}") from exc

    if not isinstance(data, dict):
        raise ProviderParseError("la respuesta JSON no es un objeto")

    try:
        score = float(data.get("score", 0))
    except (TypeError, ValueError) as exc:
        raise ProviderParseError("score no numérico") from exc

    score = max(0.0, min(100.0, score))
    reason = str(data.get("reason", "Evaluado por IA")).strip()
    reason = re.sub(r"\s+", " ", reason)[:400]

    return LLMResult(
        score=score,
        reason=reason,
        skills_match=_as_string_list(data.get("skills_match")),
        skills_gap=_as_string_list(data.get("skills_gap")),
        model=model,
        provider=provider,
        raw=raw,
    )
