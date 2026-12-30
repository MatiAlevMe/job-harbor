"""Tests for the generic OpenAI-compatible provider (Groq and similar)."""

import unittest

from job_harbor.providers import OpenAICompatibleProvider
from job_harbor.resilience import ResilienceError


class FakeHttp:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post_json(self, url, payload, **kwargs):
        self.calls.append((url, payload, kwargs))
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def close(self):
        pass


def response(score: int) -> dict:
    return {
        "choices": [
            {"message": {"content": f'{{"score": {score}, "reason": "ok"}}'}}
        ]
    }


class OpenAICompatibleTest(unittest.TestCase):
    def test_unavailable_without_key(self):
        provider = OpenAICompatibleProvider(
            ["m"], api_key="", base_url="https://api.groq.com", http=FakeHttp([])
        )

        self.assertFalse(provider.available())
        with self.assertRaises(ResilienceError):
            provider.evaluate("prompt", "m")

    def test_posts_and_parses(self):
        http = FakeHttp([response(71)])
        provider = OpenAICompatibleProvider(
            ["openai/gpt-oss-120b"],
            api_key="key",
            base_url="https://api.groq.com/openai/v1",
            http=http,
        )

        result = provider.evaluate("prompt", "openai/gpt-oss-120b")

        self.assertEqual(71, result.score)
        self.assertEqual("openai", result.provider)
        url, payload, kwargs = http.calls[0]
        self.assertEqual(
            "https://api.groq.com/openai/v1/chat/completions", url
        )
        self.assertEqual({"Authorization": "Bearer key"}, kwargs["headers"])
        self.assertEqual("json_object", payload["response_format"]["type"])

    def test_retries_without_response_format_on_400(self):
        http = FakeHttp(
            [
                ResilienceError("bad request", retryable=False, status=400),
                response(50),
            ]
        )
        provider = OpenAICompatibleProvider(
            ["m"], api_key="key", base_url="https://x", http=http
        )

        self.assertEqual(50, provider.evaluate("prompt", "m").score)
        self.assertNotIn("response_format", http.calls[1][1])

    def test_custom_path_is_normalized(self):
        http = FakeHttp([response(10)])
        provider = OpenAICompatibleProvider(
            ["m"],
            api_key="key",
            base_url="https://x/",
            path="v1/chat/completions",
            http=http,
        )

        provider.evaluate("prompt", "m")

        self.assertEqual("https://x/v1/chat/completions", http.calls[0][0])


if __name__ == "__main__":
    unittest.main()
