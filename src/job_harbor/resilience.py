"""Rate limiting, retry with backoff and circuit breaking.

The module is shared by HTTP scrapers and LLM providers. It deliberately has no
knowledge of job data or providers: callers pass a callable and classify errors
with ``ResilienceError``.
"""

from __future__ import annotations

import datetime
import email.utils
import os
import random
import threading
import time
from typing import Callable, Optional, TypeVar
from urllib.parse import urlparse

import requests

T = TypeVar("T")

RETRYABLE_STATUS = {429, 500, 502, 503, 504}
NON_RETRYABLE_STATUS = {400, 401, 403, 404, 405, 409, 422}

DEFAULT_USER_AGENT = (
    "job-harbor/0.1 (+https://github.com/MatiAlevMe/job-harbor)"
)


class ResilienceError(Exception):
    """An error that may be retried, with optional HTTP metadata."""

    def __init__(
        self,
        message: str,
        *,
        retryable: bool = False,
        status: Optional[int] = None,
        retry_after: Optional[float] = None,
    ):
        super().__init__(message)
        self.retryable = retryable
        self.status = status
        self.retry_after = retry_after

    def __str__(self) -> str:
        message = super().__str__()
        if self.status is None:
            return message
        return f"[{self.status}] {message}"


def env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def parse_retry_after(value: Optional[str]) -> Optional[float]:
    """Parse ``Retry-After`` as seconds or an HTTP date."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return max(0.0, float(text))
    except ValueError:
        pass
    try:
        parsed = email.utils.parsedate_to_datetime(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=datetime.timezone.utc)
        now = datetime.datetime.now(datetime.timezone.utc)
        return max(0.0, (parsed - now).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return None


class RateLimiter:
    """Minimum interval between calls for one key (host or provider)."""

    def __init__(
        self,
        min_interval: float,
        *,
        jitter: float = 0.2,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.min_interval = max(0.0, float(min_interval))
        self.jitter = max(0.0, float(jitter))
        self._clock = clock
        self._sleep = sleep
        self._next_allowed = 0.0
        self._lock = threading.Lock()

    def acquire(self) -> None:
        if self.min_interval <= 0:
            return
        with self._lock:
            now = self._clock()
            wait = self._next_allowed - now
            if wait > 0:
                self._sleep(wait)
                now = self._clock()
            interval = self.min_interval
            if self.jitter:
                interval *= 1.0 + random.uniform(-self.jitter, self.jitter)
            self._next_allowed = now + max(0.0, interval)


_LIMITERS: dict[str, RateLimiter] = {}
_LIMITERS_LOCK = threading.Lock()


def get_rate_limiter(key: str, min_interval: float) -> RateLimiter:
    """Return a process-wide limiter for ``key``.

    Tests and local runs can disable waiting with
    ``JOB_HARBOR_RATE_LIMIT_DISABLED=1``.
    """
    if env_bool("JOB_HARBOR_RATE_LIMIT_DISABLED"):
        return RateLimiter(0.0)
    with _LIMITERS_LOCK:
        limiter = _LIMITERS.get(key)
        if limiter is None:
            limiter = RateLimiter(min_interval)
            _LIMITERS[key] = limiter
        return limiter


def reset_rate_limiters() -> None:
    with _LIMITERS_LOCK:
        _LIMITERS.clear()


def backoff_delay(
    attempt: int,
    *,
    base: float = 2.0,
    factor: float = 2.0,
    max_delay: float = 60.0,
    jitter: str = "full",
    retry_after: Optional[float] = None,
) -> float:
    """Return the delay before the next attempt.

    ``attempt`` starts at 0. ``Retry-After`` wins over the computed delay.
    """
    if retry_after is not None:
        return max(0.0, float(retry_after))
    raw = min(max_delay, base * (factor ** max(0, attempt)))
    if raw <= 0 or jitter == "none":
        return raw
    if jitter == "full":
        return random.uniform(0.0, raw)
    if jitter == "equal":
        return raw / 2.0 + random.uniform(0.0, raw / 2.0)
    raise ValueError(f"jitter desconocido: {jitter}")


def retry_call(
    func: Callable[[], T],
    *,
    attempts: int = 5,
    base: float = 2.0,
    factor: float = 2.0,
    max_delay: float = 60.0,
    jitter: str = "full",
    sleep: Callable[[float], None] = time.sleep,
    on_retry: Optional[Callable[[int, Exception, float], None]] = None,
) -> T:
    """Call ``func`` and retry only ``ResilienceError(retryable=True)``."""
    total = max(1, attempts)
    last_exc: Optional[Exception] = None
    for attempt in range(total):
        try:
            return func()
        except Exception as exc:  # noqa: BLE001 - classification is explicit
            last_exc = exc
            if not getattr(exc, "retryable", False) or attempt >= total - 1:
                raise
            delay = backoff_delay(
                attempt,
                base=base,
                factor=factor,
                max_delay=max_delay,
                jitter=jitter,
                retry_after=getattr(exc, "retry_after", None),
            )
            if on_retry:
                on_retry(attempt + 1, exc, delay)
            sleep(delay)
    if last_exc:
        raise last_exc
    raise RuntimeError("retry_call terminó sin resultado")


class CircuitBreaker:
    """Open after ``failure_threshold`` consecutive failures.

    The breaker is intentionally per model/provider key. A bad model name should
    not disable a working model of the same provider.
    """

    def __init__(
        self,
        *,
        failure_threshold: int = 3,
        cooldown: float = 900.0,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.failure_threshold = max(1, int(failure_threshold))
        self.cooldown = max(0.0, float(cooldown))
        self._clock = clock
        self._state = "closed"
        self._failures = 0
        self._opened_at: Optional[float] = None
        self._lock = threading.Lock()

    def allow(self) -> bool:
        with self._lock:
            if self._state == "closed":
                return True
            if self._state == "open":
                if self._clock() - (self._opened_at or 0.0) >= self.cooldown:
                    self._state = "half-open"
                    return True
                return False
            return True

    def record_success(self) -> None:
        with self._lock:
            self._state = "closed"
            self._failures = 0
            self._opened_at = None

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._state == "half-open" or self._failures >= self.failure_threshold:
                self._state = "open"
                self._opened_at = self._clock()

    @property
    def state(self) -> str:
        with self._lock:
            if (
                self._state == "open"
                and self._opened_at is not None
                and self._clock() - self._opened_at >= self.cooldown
            ):
                return "half-open"
            return self._state


class HttpClient:
    """Small requests wrapper with per-host rate limiting and retries."""

    def __init__(
        self,
        *,
        user_agent: str = DEFAULT_USER_AGENT,
        timeout: float = 20.0,
        session: Optional[requests.Session] = None,
        rate_limits: Optional[dict[str, float]] = None,
        retry_attempts: int = 5,
        retry_base: float = 2.0,
        retry_max_delay: float = 60.0,
        jitter: str = "full",
        sleep: Callable[[float], None] = time.sleep,
        on_retry: Optional[Callable[[int, Exception, float], None]] = None,
    ):
        self.session = session or requests.Session()
        self.session.headers.setdefault("User-Agent", user_agent)
        self.timeout = timeout
        self.rate_limits = rate_limits or {}
        self.retry_attempts = retry_attempts
        self.retry_base = retry_base
        self.retry_max_delay = retry_max_delay
        self.jitter = jitter
        self._sleep = sleep
        self._on_retry = on_retry

    def request(self, method: str, url: str, **kwargs) -> requests.Response:
        host = urlparse(url).netloc.lower() or url
        interval = self.rate_limits.get(
            host, env_float("JOB_HARBOR_HTTP_RATE_SECONDS", 1.0)
        )
        limiter = get_rate_limiter(host, interval)

        def do_request() -> requests.Response:
            limiter.acquire()
            try:
                response = self.session.request(
                    method, url, timeout=self.timeout, **kwargs
                )
            except (requests.Timeout, requests.ConnectionError) as exc:
                raise ResilienceError(str(exc), retryable=True) from exc
            if response.status_code in RETRYABLE_STATUS:
                raise ResilienceError(
                    f"HTTP {response.status_code}",
                    retryable=True,
                    status=response.status_code,
                    retry_after=parse_retry_after(
                        response.headers.get("Retry-After")
                    ),
                )
            if response.status_code >= 400:
                raise ResilienceError(
                    f"HTTP {response.status_code}: {response.text[:200]}",
                    retryable=False,
                    status=response.status_code,
                )
            return response

        return retry_call(
            do_request,
            attempts=self.retry_attempts,
            base=self.retry_base,
            max_delay=self.retry_max_delay,
            jitter=self.jitter,
            sleep=self._sleep,
            on_retry=self._on_retry,
        )

    def get_json(self, url: str, **kwargs) -> dict:
        return self.request("GET", url, **kwargs).json()

    def post_json(self, url: str, payload: dict, **kwargs) -> dict:
        return self.request("POST", url, json=payload, **kwargs).json()

    def close(self) -> None:
        self.session.close()
