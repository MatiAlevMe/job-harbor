"""Ordered LLM provider chain with budget and circuit breakers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from ..resilience import CircuitBreaker, env_float, env_int
from .base import LLMProvider, LLMResult


@dataclass
class ChainStats:
    calls: int = 0
    successes: int = 0
    failures: int = 0
    skipped: int = 0
    models_used: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    @property
    def last_error(self) -> str:
        return self.errors[-1] if self.errors else ""


class LLMChain:
    def __init__(
        self,
        providers: list[LLMProvider],
        *,
        max_calls: Optional[int] = None,
        failure_threshold: int = 3,
        cooldown: float = 900.0,
    ):
        self.providers = [provider for provider in providers if provider is not None]
        self.max_calls = max(
            1,
            int(
                max_calls
                if max_calls is not None
                else env_int("LLM_MAX_CALLS", 60)
            ),
        )
        self.stats = ChainStats()
        threshold = env_int("LLM_BREAKER_FAILURES", failure_threshold)
        cooldown_value = env_float("LLM_BREAKER_COOLDOWN_SECONDS", cooldown)
        self._breakers = {
            self._key(provider, model): CircuitBreaker(
                failure_threshold=threshold,
                cooldown=cooldown_value,
            )
            for provider in self.providers
            for model in provider.models
        }

    @staticmethod
    def _key(provider: LLMProvider, model: str) -> str:
        return f"{provider.name}:{model}"

    def model_names(self) -> list[tuple[str, str]]:
        return [
            (provider.name, model)
            for provider in self.providers
            for model in provider.models
        ]

    def evaluate(self, prompt: str) -> Optional[LLMResult]:
        for provider in self.providers:
            if not provider.available():
                continue
            for model in provider.models:
                if self.stats.calls >= self.max_calls:
                    self.stats.skipped += 1
                    return None

                key = self._key(provider, model)
                breaker = self._breakers.get(key)
                if breaker is not None and not breaker.allow():
                    self.stats.skipped += 1
                    continue

                self.stats.calls += 1
                try:
                    result = provider.evaluate(prompt, model)
                except Exception as exc:  # noqa: BLE001 - provider errors are expected
                    self.stats.failures += 1
                    self.stats.errors.append(f"{key}: {exc}")
                    status = getattr(exc, "status", None)
                    if breaker is not None and (
                        getattr(exc, "retryable", False)
                        or status in {401, 403, 404}
                    ):
                        breaker.record_failure()
                    continue

                if breaker is not None:
                    breaker.record_success()
                self.stats.successes += 1
                self.stats.models_used[model] = (
                    self.stats.models_used.get(model, 0) + 1
                )
                return result
        return None

    def close(self) -> None:
        for provider in self.providers:
            provider.close()
