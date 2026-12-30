"""Computrabajo scraper — general Chilean job board (HTML, no auth).

Each query maps to ``/trabajo-de-{keyword}-en-valparaiso`` and returns about 20
cards. A card carries the title, the company, the location and a relative date;
the list has no snippet, so the description is built from those fields. The
source is opt-in and never touches the endpoints disallowed by robots
(``/_services/`` and ``/Ajax/``).
"""

import datetime
import re
import unicodedata
from typing import Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .base import Scraper
from ..model import Job

BASE_URL = "https://cl.computrabajo.com"
REGION_SLUG = "valparaiso"
SEARCH_PATH = "/trabajo-de-{keyword}-en-" + REGION_SLUG

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "es-CL,es;q=0.9",
}

RELATIVE_DATE_RE = re.compile(
    r"hace\s+(\d+)\s+(minuto|hora|d[ií]a|semana|mes)", re.IGNORECASE
)
REMOTE_WORDS = ("remoto", "remota", "teletrabajo", "home office")
NO_RESULTS_MARKER = "no hay ofertas"


def has_no_results(soup: BeautifulSoup) -> bool:
    """Recognize the board's empty-results page instead of a markup change."""
    return NO_RESULTS_MARKER in soup.get_text(" ", strip=True).lower()


def slugify(keyword: str) -> str:
    """Turn ``Tecnólogo Médico`` into ``tecnologo-medico``."""
    decomposed = unicodedata.normalize("NFKD", str(keyword or ""))
    ascii_text = decomposed.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text).strip("-")
    return slug


def parse_relative_date(
    text: str, today: Optional[datetime.date] = None
) -> Optional[str]:
    """Convert the card date into an ISO date.

    ``Hace N horas`` counts as today; larger units are subtracted. Anything
    that is not a known relative date returns ``None``.
    """
    value = " ".join(str(text or "").split()).lower()
    if not value:
        return None
    base = today or datetime.date.today()
    if value in {"hoy", "hace instantes", "hace unos minutos"}:
        return base.isoformat()
    if value == "ayer":
        return (base - datetime.timedelta(days=1)).isoformat()
    if "mas de un mes" in value or "más de un mes" in value:
        return (base - datetime.timedelta(days=30)).isoformat()
    match = RELATIVE_DATE_RE.search(value)
    if not match:
        return None
    amount = int(match.group(1))
    unit = match.group(2)
    days = {"minuto": 0, "hora": 0, "dia": 1, "día": 1, "semana": 7, "mes": 30}
    return (base - datetime.timedelta(days=days[unit] * amount)).isoformat()


class ComputrabajoScraper(Scraper):
    def __init__(
        self,
        headless: bool = True,
        http=None,
        queries: Optional[list[str]] = None,
    ):
        super().__init__(headless=headless, http=http)
        self.queries = [str(query) for query in (queries or [])]

    def scrape(self, query: Optional[str] = None, limit: int = 20) -> list[Job]:
        queries = [query] if query else self.queries
        if not queries:
            return []

        per_query = max(3, limit // len(queries) + 1) if not query else limit
        jobs: list[Job] = []
        seen_urls: set[str] = set()
        errors: list[str] = []

        for keyword in queries:
            if len(jobs) >= limit:
                break
            slug = slugify(keyword)
            if not slug:
                errors.append(f"query sin slug: {keyword}")
                continue
            url = f"{BASE_URL}{SEARCH_PATH.format(keyword=slug)}"
            try:
                response = self.http.request("GET", url, headers=HEADERS)
            except Exception as exc:  # noqa: BLE001 - source errors are reported by the caller
                errors.append(str(exc)[:160])
                continue

            soup = BeautifulSoup(response.text, "html.parser")
            cards = soup.select("article.box_offer")
            if not cards and not has_no_results(soup):
                errors.append(f"sin tarjetas para '{keyword}'")
                continue

            collected = 0
            for card in cards:
                if collected >= per_query or len(jobs) >= limit:
                    break
                job = self._parse_card(card)
                if job is None or job.url in seen_urls:
                    continue
                seen_urls.add(job.url)
                jobs.append(job)
                collected += 1

        if not jobs and errors:
            raise RuntimeError(
                "Computrabajo no devolvió ofertas: " + "; ".join(errors[:2])
            )
        return jobs[:limit]

    def _parse_card(self, card) -> Optional[Job]:
        link = card.select_one("h2 a.js-o-link") or card.select_one("h2 a")
        if link is None or not link.get("href"):
            return None
        title = link.get_text(" ", strip=True)
        if not title:
            return None
        # The card link carries a ``#lc=...`` fragment that is not part of the offer.
        url = urljoin(BASE_URL, str(link["href"]).split("#", 1)[0])

        company = self._company(card) or "Sin especificar"
        location = self._location(card) or "Chile"
        date_node = card.select_one("p.fs13")
        posted_date = parse_relative_date(
            date_node.get_text(" ", strip=True) if date_node is not None else ""
        )

        description = " · ".join(
            part for part in (title, company, location) if part
        )

        return Job(
            title=title,
            company=company,
            location=location,
            remote=self._is_remote(title, company, location),
            url=url,
            description=description[:3000],
            source="computrabajo",
            posted_date=posted_date,
        )

    def _company(self, card) -> str:
        block = card.select_one("p.dFlex")
        if block is None:
            return ""
        for rating in block.select("span.fx_none"):
            rating.decompose()
        return block.get_text(" ", strip=True)

    def _location(self, card) -> str:
        span = card.select_one("p.fs16:not(.dFlex) span.mr10")
        if span is not None:
            return span.get_text(" ", strip=True)
        block = card.select_one("p.fs16:not(.dFlex)")
        return block.get_text(" ", strip=True) if block else ""

    def _is_remote(self, *parts: str) -> bool:
        haystack = " ".join(parts).lower()
        return any(word in haystack for word in REMOTE_WORDS)
