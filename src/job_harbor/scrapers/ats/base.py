"""Base types shared by the direct ATS adapters.

Each ATS (Greenhouse, Lever, Ashby, Workable, Teamtailor) exposes a public job
board. An adapter knows one API shape; the registry decides which companies to
query. Nothing here scores jobs: adapters only normalize postings into ``Job``.
"""

from __future__ import annotations

import html
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from bs4 import BeautifulSoup

from ...model import Job
from ...resilience import DEFAULT_USER_AGENT, HttpClient

MAX_DESCRIPTION = 4000

REMOTE_RE = re.compile(
    r"\b(?:remote|remoto|remota|anywhere|worldwide|distributed|fully remote|"
    r"home[\s-]?based|home[\s-]?office|teletrabajo|work from home)\b",
    re.IGNORECASE,
)
HYBRID_RE = re.compile(r"\b(?:hybrid|h[ií]brido|mixed)\b", re.IGNORECASE)

TECH_TITLE_RE = re.compile(
    r"\b(?:engineer|engineering|developer|software|backend|back[\s-]?end|"
    r"frontend|front[\s-]?end|full[\s-]?stack|devops|sre|platform|"
    r"data|machine[\s-]?learning|ml|ai|qa|quality|test|automation|"
    r"security|cloud|infrastructure|python|javascript|typescript|ruby|"
    r"rails|react|node|api|database|architect|technical|analytics)\b",
    re.IGNORECASE,
)


def is_tech_title(title: str) -> bool:
    """Light relevance filter, consistent with the other scrapers.

    ATS boards list every department alphabetically; without this filter a
    per-company cap would fill up with accounting or sales roles.
    """
    return bool(TECH_TITLE_RE.search(title or ""))


@dataclass(frozen=True)
class Company:
    """One company in the private registry."""

    name: str
    ats: str
    slug: str
    priority: int = 100
    careers_url: str = ""
    watchlist: bool = False
    enabled: bool = True


def clean_html(value: object) -> str:
    """Decode HTML entities, strip tags and collapse whitespace."""
    if value is None:
        return ""
    text = html.unescape(str(value))
    if not text:
        return ""
    return BeautifulSoup(text, "html.parser").get_text(" ", strip=True)


def detect_remote(
    location: str = "",
    workplace: str = "",
    flag: Optional[bool] = None,
) -> bool:
    """Infer remote work from an explicit flag or the location/workplace text."""
    if flag is not None:
        return bool(flag)
    text = f"{location} {workplace}".strip()
    if HYBRID_RE.search(text):
        return False
    return bool(REMOTE_RE.search(text))


def iso_date(value: object) -> Optional[str]:
    """Normalize the many ATS date formats to ``YYYY-MM-DD``."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return _from_epoch(float(value))
    text = str(value).strip()
    if not text:
        return None
    if text.isdigit():
        return _from_epoch(float(text))
    if re.match(r"^\d{4}-\d{2}-\d{2}", text):
        return text[:10]
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            from email.utils import parsedate_to_datetime

            parsed = parsedate_to_datetime(text)
        except (TypeError, ValueError):
            return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc)
    return parsed.date().isoformat()


def _from_epoch(value: float) -> Optional[str]:
    if value <= 0:
        return None
    # Lever uses milliseconds; seconds are below 10^11.
    if value > 10_000_000_000:
        value /= 1000.0
    try:
        return datetime.fromtimestamp(value, tz=timezone.utc).date().isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def join_description(*parts: object) -> str:
    """Join non-empty text parts and cap the result."""
    chunks = [str(part).strip() for part in parts if part and str(part).strip()]
    return "\n\n".join(chunks)[:MAX_DESCRIPTION]


class ATSAdapter(ABC):
    """Fetch and normalize postings for one ATS."""

    ats: str = ""
    hosts: tuple[str, ...] = ()

    def __init__(self, http: Optional[HttpClient] = None):
        self.http = http or HttpClient(
            user_agent=DEFAULT_USER_AGENT,
            rate_limits={host: 1.0 for host in self.hosts},
        )

    @abstractmethod
    def fetch_jobs(self, company: Company, limit: int = 15) -> list[Job]:
        """Return up to ``limit`` normalized jobs for ``company``."""
        ...
