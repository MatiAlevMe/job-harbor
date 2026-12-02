import os
import unittest
from unittest import mock

from job_harbor.matcher.llm import LLMMatcher
from job_harbor.model import Job, Profile
from job_harbor.providers import (
    DEFAULT_OPENCODE_MODELS,
    LLMChain,
    LLMResult,
    OpenCodeGoProvider,
    ProviderParseError,
    build_chain,
    parse_json_response,
)
from job_harbor.resilience import ResilienceError


class FakeProvider:
    def __init__(self, name, models, outcomes, available=True):
        self.name = name
        self.models = models
        self.outcomes = outcomes
        self._available = available
        self.calls = []

    def available(self):
        return self._available

    def evaluate(self, prompt, model):
        self.calls.append(model)
        outcome = self.outcomes[model]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    def close(self):
        pass


class FakeHttp:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def post_json(self, url, payload, **kwargs):
        self.calls.append((url, payload, kwargs))
        if self.error is not None:
            raise self.error
        return self.response

    def get_json(self, url, **kwargs):
        return {}

    def close(self):
        pass


class FakeChain:
    def __init__(self, result=None):
        self.result = result
        self.models = [("fake", "model-a"), ("fake", "model-b")]

    def evaluate(self, prompt):
        return self.result

    def model_names(self):
        return self.models

    def close(self):
        pass


def _result(score=70, provider="fake", model="model-a"):
    return LLMResult(
        score=score,
        reason="calza",
        skills_match=["Python"],
        skills_gap=["Java"],
        model=model,
        provider=provider,
    )


class ChainTest(unittest.TestCase):
    def test_falls_back_to_next_provider(self):
        first = FakeProvider(
            "first",
            ["m1"],
            {"m1": ResilienceError("quota", retryable=True, status=429)},
        )
        second = FakeProvider("second", ["m2"], {"m2": _result(provider="second")})

        chain = LLMChain([first, second], max_calls=10)
        result = chain.evaluate("prompt")

        self.assertIsNotNone(result)
        self.assertEqual(result.provider, "second")
        self.assertEqual(chain.stats.calls, 2)
        self.assertEqual(chain.stats.failures, 1)

    def test_returns_none_when_budget_is_exhausted(self):
        first = FakeProvider(
            "first",
            ["m1"],
            {"m1": ResilienceError("quota", retryable=True, status=429)},
        )
        second = FakeProvider("second", ["m2"], {"m2": _result()})

        chain = LLMChain([first, second], max_calls=1)
        result = chain.evaluate("prompt")

        self.assertIsNone(result)
        self.assertEqual(chain.stats.calls, 1)
        self.assertEqual(chain.stats.skipped, 1)
        self.assertEqual(second.calls, [])

    def test_skips_unavailable_provider(self):
        first = FakeProvider("first", ["m1"], {"m1": _result()}, available=False)
        second = FakeProvider("second", ["m2"], {"m2": _result(provider="second")})

        chain = LLMChain([first, second], max_calls=10)
        result = chain.evaluate("prompt")

        self.assertEqual(result.provider, "second")
        self.assertEqual(first.calls, [])

    def test_breaker_skips_failing_model(self):
        first = FakeProvider(
            "first",
            ["m1", "m2"],
            {
                "m1": ResilienceError("quota", retryable=True, status=429),
                "m2": _result(provider="first", model="m2"),
            },
        )

        chain = LLMChain([first], max_calls=10, failure_threshold=1)
        first_result = chain.evaluate("prompt")
        second_result = chain.evaluate("prompt")

        self.assertEqual(first_result.model, "m2")
        self.assertEqual(second_result.model, "m2")
        self.assertEqual(first.calls, ["m1", "m2", "m2"])
        self.assertGreaterEqual(chain.stats.skipped, 1)

    def test_breaker_records_non_retryable_auth_errors(self):
        provider = FakeProvider(
            "first",
            ["m1"],
            {"m1": ResilienceError("unauthorized", retryable=False, status=401)},
        )
        chain = LLMChain([provider], max_calls=10, failure_threshold=1)

        self.assertIsNone(chain.evaluate("prompt"))
        self.assertIsNone(chain.evaluate("prompt"))

        self.assertEqual(provider.calls, ["m1"])
        self.assertGreaterEqual(chain.stats.skipped, 1)


class ProviderDefaultsTest(unittest.TestCase):
    def test_default_opencode_models_exclude_deepseek(self):
        self.assertEqual(DEFAULT_OPENCODE_MODELS, ["mimo-v2.6-flash"])

    def test_opencode_uses_mimo_by_default(self):
        with mock.patch.dict(os.environ, {"OPENCODE_GO_MODELS": ""}):
            chain = build_chain("opencode")
        models = [model for _provider, model in chain.model_names()]
        self.assertEqual(models, ["mimo-v2.6-flash"])

    def test_opencode_timeout_and_retries_are_configurable(self):
        with mock.patch.dict(
            os.environ,
            {
                "OPENCODE_TIMEOUT_SECONDS": "30",
                "OPENCODE_RETRY_ATTEMPTS": "2",
            },
        ):
            provider = OpenCodeGoProvider(["mimo-v2.6-flash"], api_key="secret")

        self.assertEqual(provider.http.timeout, 30.0)
        self.assertEqual(provider.http.retry_attempts, 2)


class OpenCodeProviderTest(unittest.TestCase):
    def _response(self, content):
        return {"choices": [{"message": {"content": content}}]}

    def test_posts_expected_payload_and_headers(self):
        http = FakeHttp(
            response=self._response(
                '{"score": 88, "skills_match": ["Python"], '
                '"skills_gap": ["Java"], "reason": "buen encaje"}'
            )
        )
        provider = OpenCodeGoProvider(
            ["deepseek-v4.1-flash"],
            api_key="secret",
            base_url="https://opencode.ai/inference/go",
            session_id="ses_test",
            http=http,
        )

        result = provider.evaluate("prompt", "deepseek-v4.1-flash")

        self.assertEqual(result.score, 88)
        self.assertEqual(result.provider, "opencode")
        self.assertEqual(result.model, "deepseek-v4.1-flash")

        url, payload, kwargs = http.calls[0]
        self.assertEqual(
            url,
            "https://opencode.ai/inference/go/openai/v1/chat/completions",
        )
        self.assertEqual(payload["model"], "deepseek-v4.1-flash")
        self.assertEqual(payload["messages"][0]["content"], "prompt")
        self.assertEqual(payload["response_format"], {"type": "json_object"})
        self.assertEqual(
            kwargs["headers"]["Authorization"], "Bearer secret"
        )
        self.assertEqual(
            kwargs["headers"]["x-opencode-session"], "ses_test"
        )

    def test_not_available_without_key(self):
        provider = OpenCodeGoProvider(
            ["m"], api_key="", http=FakeHttp(response=self._response("{}"))
        )
        self.assertFalse(provider.available())
        with self.assertRaises(ResilienceError):
            provider.evaluate("prompt", "m")

    def test_http_error_is_propagated(self):
        provider = OpenCodeGoProvider(
            ["m"],
            api_key="secret",
            http=FakeHttp(
                error=ResilienceError(
                    "unauthorized", retryable=False, status=401
                )
            ),
        )
        with self.assertRaises(ResilienceError) as context:
            provider.evaluate("prompt", "m")
        self.assertEqual(context.exception.status, 401)


class ParseResponseTest(unittest.TestCase):
    def test_accepts_markdown_fences_and_prefix(self):
        result = parse_json_response(
            'Aquí va:\n```json\n{"score": 120, "reason": "ok"}\n```',
            provider="fake",
            model="m",
        )
        self.assertEqual(result.score, 100.0)
        self.assertEqual(result.reason, "ok")

    def test_rejects_invalid_json(self):
        with self.assertRaises(ProviderParseError):
            parse_json_response("no json", provider="fake", model="m")


class MatcherIdentityTest(unittest.TestCase):
    def setUp(self):
        self.profile = Profile(
            title="Ingeniero Civil Informático",
            skills=["Python", "SQL"],
            experience_years=1.5,
            raw_text="Perfil de prueba",
        )
        self.job = Job(
            title="Backend Engineer",
            company="Acme",
            location="Remote Chile",
            remote=True,
            url="https://example.com/1",
            description="Python y SQL",
        )

    def test_cache_keys_are_stable_and_model_specific(self):
        matcher = LLMMatcher(self.profile, chain=FakeChain())
        first = matcher.cache_keys(self.job)
        second = matcher.cache_keys(self.job)

        self.assertEqual(first, second)
        self.assertEqual(len(first), 2)
        self.assertNotEqual(first[0][1], first[1][1])

    def test_profile_change_invalidates_cache(self):
        matcher = LLMMatcher(self.profile, chain=FakeChain())
        before = matcher.cache_key(self.job, "model-a")

        changed = Profile(
            title=self.profile.title,
            skills=["Python", "SQL", "Docker"],
            experience_years=1.5,
            raw_text=self.profile.raw_text,
        )
        other = LLMMatcher(changed, chain=FakeChain())

        self.assertNotEqual(before, other.cache_key(self.job, "model-a"))

    def test_match_keeps_backward_compatible_tuple(self):
        matcher = LLMMatcher(self.profile, chain=FakeChain(result=_result(75)))
        score, reason, found, gap = matcher.match(self.job)

        self.assertEqual(score, 75)
        self.assertTrue(reason.startswith("✨ IA:"))
        self.assertEqual(found, ["Python"])
        self.assertEqual(gap, ["Java"])


if __name__ == "__main__":
    unittest.main()
