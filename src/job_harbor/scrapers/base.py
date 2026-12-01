"""Base scraper interface."""

from abc import ABC, abstractmethod
from typing import Optional

from ..model import Job
from ..resilience import DEFAULT_USER_AGENT, HttpClient

# Per-host pauses for the most sensitive sources. Other hosts use the 1 s default.
DEFAULT_RATE_LIMITS = {
    "www.linkedin.com": 2.0,
    "linkedin.com": 2.0,
    "cl.jooble.org": 2.0,
    "jooble.org": 2.0,
}


class Scraper(ABC):
    """Abstract base class for job scrapers."""

    def __init__(self, headless: bool = True, http: Optional[HttpClient] = None):
        self.headless = headless
        self.name = self.__class__.__name__.replace("Scraper", "").lower()
        self.http = http or HttpClient(
            user_agent=DEFAULT_USER_AGENT,
            rate_limits=DEFAULT_RATE_LIMITS,
        )

    @abstractmethod
    def scrape(self, query: Optional[str] = None, limit: int = 30) -> list[Job]:
        """Scrape job listings from the source."""
        ...
