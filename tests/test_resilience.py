import unittest

from job_harbor.resilience import (
    CircuitBreaker,
    HttpClient,
    RateLimiter,
    ResilienceError,
    backoff_delay,
    parse_retry_after,
    retry_call,
)


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class RateLimiterTest(unittest.TestCase):
    def test_waits_between_calls(self):
        clock = FakeClock()
        limiter = RateLimiter(
            2.0, jitter=0, clock=clock, sleep=clock.sleep
        )

        limiter.acquire()
        self.assertEqual(clock.now, 0.0)
        limiter.acquire()
        self.assertAlmostEqual(clock.now, 2.0)
        limiter.acquire()
        self.assertAlmostEqual(clock.now, 4.0)

    def test_zero_interval_does_not_wait(self):
        clock = FakeClock()
        limiter = RateLimiter(
            0.0, jitter=0, clock=clock, sleep=clock.sleep
        )
        limiter.acquire()
        limiter.acquire()
        self.assertEqual(clock.now, 0.0)


class BackoffTest(unittest.TestCase):
    def test_exponential_without_jitter(self):
        self.assertEqual(backoff_delay(0, jitter="none"), 2.0)
        self.assertEqual(backoff_delay(1, jitter="none"), 4.0)
        self.assertEqual(backoff_delay(2, jitter="none"), 8.0)
        self.assertEqual(
            backoff_delay(10, max_delay=60, jitter="none"), 60.0
        )

    def test_retry_after_wins(self):
        self.assertEqual(
            backoff_delay(0, jitter="none", retry_after=12.5), 12.5
        )

    def test_parse_retry_after_seconds(self):
        self.assertEqual(parse_retry_after("7"), 7.0)
        self.assertIsNone(parse_retry_after("not-a-date"))


class RetryTest(unittest.TestCase):
    def test_retries_retryable_until_success(self):
        attempts = []
        sleeps = []

        def flaky():
            attempts.append(1)
            if len(attempts) < 3:
                raise ResilienceError("boom", retryable=True)
            return "ok"

        result = retry_call(
            flaky,
            attempts=5,
            base=1.0,
            factor=2.0,
            jitter="none",
            sleep=sleeps.append,
        )

        self.assertEqual(result, "ok")
        self.assertEqual(len(attempts), 3)
        self.assertEqual(sleeps, [1.0, 2.0])

    def test_does_not_retry_non_retryable(self):
        attempts = []

        def fail():
            attempts.append(1)
            raise ResilienceError("bad request", retryable=False, status=400)

        with self.assertRaises(ResilienceError):
            retry_call(
                fail,
                attempts=5,
                jitter="none",
                sleep=lambda _seconds: None,
            )

        self.assertEqual(len(attempts), 1)


class FakeResponse:
    def __init__(self, status_code, headers=None, text=""):
        self.status_code = status_code
        self.headers = headers or {}
        self.text = text

    def json(self):
        return {}


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.headers = {}
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self.responses.pop(0)

    def close(self):
        pass


class HttpClientTest(unittest.TestCase):
    def _client(self, session):
        return HttpClient(
            session=session,
            retry_attempts=2,
            retry_base=0.0,
            jitter="none",
            sleep=lambda _seconds: None,
            rate_limits={"example.com": 0.0},
        )

    def test_retries_429(self):
        session = FakeSession(
            [
                FakeResponse(429, {"Retry-After": "0"}),
                FakeResponse(200),
            ]
        )
        client = self._client(session)

        response = client.request("GET", "https://example.com/jobs")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(session.calls), 2)

    def test_does_not_retry_400(self):
        session = FakeSession([FakeResponse(400, text="bad request")])
        client = self._client(session)

        with self.assertRaises(ResilienceError) as context:
            client.request("GET", "https://example.com/jobs")

        self.assertEqual(len(session.calls), 1)
        self.assertFalse(context.exception.retryable)
        self.assertEqual(context.exception.status, 400)


class CircuitBreakerTest(unittest.TestCase):
    def test_opens_and_recovers(self):
        clock = FakeClock()
        breaker = CircuitBreaker(
            failure_threshold=2, cooldown=10.0, clock=clock
        )

        self.assertTrue(breaker.allow())
        breaker.record_failure()
        self.assertTrue(breaker.allow())
        breaker.record_failure()
        self.assertFalse(breaker.allow())
        self.assertEqual(breaker.state, "open")

        clock.now = 10.0
        self.assertTrue(breaker.allow())
        self.assertEqual(breaker.state, "half-open")

        breaker.record_success()
        self.assertEqual(breaker.state, "closed")


if __name__ == "__main__":
    unittest.main()
