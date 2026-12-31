"""Chiletrabajos scraper — general Chilean job board (HTML, no auth).

The board returns 30 cards per search page and exposes the full description on
the job detail page. Queries and the optional region code come from the
runtime config; the source is disabled unless a config enables it.

When a query has no offers of its own, the board answers with its default
regional listing instead of an empty page. A page whose card titles never
mention the query is therefore not a result page, and the scraper discards it
so that fallback listing does not fill the pool.

Adjacent roles are a second source of noise: a broad query such as
``laboratorio clínico`` also returns secretaries, nursing assistants and sales
roles. ``title_keywords`` keeps only the cards whose title mentions one of the
declared terms; without the key the scraper keeps every card, as before.
"""

import re
import unicodedata
from typing import Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .base import Scraper
from ..model import Job

BASE_URL = "https://www.chiletrabajos.cl"
SEARCH_URL = f"{BASE_URL}/encuentra-un-empleo"

MAX_DETAIL_FETCHES = 10

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "es-CL,es;q=0.9",
}

MONTHS = {
    "enero": 1,
    "febrero": 2,
    "marzo": 3,
    "abril": 4,
    "mayo": 5,
    "junio": 6,
    "julio": 7,
    "agosto": 8,
    "septiembre": 9,
    "setiembre": 9,
    "octubre": 10,
    "noviembre": 11,
    "diciembre": 12,
}

DATE_RE = re.compile(
    r"(\d{1,2})\s+de\s+([A-Za-zÁÉÍÓÚáéíóúñ]+)\s+de\s+(\d{4})"
)


def _fold(text: str) -> str:
    """Lowercase and strip accents so ``tecnólogo`` matches ``tecnologo``."""
    normalized = unicodedata.normalize("NFKD", text or "")
    return normalized.encode("ascii", "ignore").decode().lower()


def parse_date(text: str) -> Optional[str]:
    """Convert ``28 de Diciembre de 2026`` into ``2026-12-28``."""
    match = DATE_RE.search(text or "")
    if not match:
        return None
    month = MONTHS.get(match.group(2).lower())
    if not month:
        return None
    return f"{int(match.group(3)):04d}-{month:02d}-{int(match.group(1)):02d}"


class ChiletrabajosScraper(Scraper):
    def __init__(
        self,
        headless: bool = True,
        http=None,
        queries: Optional[list[str]] = None,
        region: Optional[int] = None,
        title_keywords: Optional[list[str]] = None,
    ):
        super().__init__(headless=headless, http=http)
        self.queries = [str(query) for query in (queries or [])]
        self.region = int(region) if region else None
        self.title_keywords = [str(keyword) for keyword in (title_keywords or [])]

    def scrape(self, query: Optional[str] = None, limit: int = 20) -> list[Job]:
        queries = [query] if query else self.queries
        if not queries:
            return []

        per_query = max(3, limit // len(queries) + 1) if not query else limit
        jobs: list[Job] = []
        seen_urls: set[str] = set()

        for keyword in queries:
            if len(jobs) >= limit:
                break
            params = {"2": keyword}
            if self.region:
                params["13"] = self.region
            try:
                response = self.http.request(
                    "GET", SEARCH_URL, params=params, headers=HEADERS
                )
            except Exception:
                continue

            soup = BeautifulSoup(response.text, "html.parser")
            if not self._answers_query(soup, keyword):
                continue

            collected = 0
            for card in soup.select("div.job-item"):
                if collected >= per_query or len(jobs) >= limit:
                    break
                job = self._parse_card(card)
                if job is None or job.url in seen_urls:
                    continue
                if not self._matches_title(job.title):
                    continue
                seen_urls.add(job.url)
                jobs.append(job)
                collected += 1

        self._enrich_descriptions(jobs)
        return jobs[:limit]

    def _matches_title(self, title: str) -> bool:
        """Return whether ``title`` mentions one of the configured keywords.

        Empty ``title_keywords`` keeps every card, so a config that does not
        declare the key behaves as before.
        """
        if not self.title_keywords:
            return True
        folded = _fold(title)
        return any(_fold(keyword) in folded for keyword in self.title_keywords)

    def _answers_query(self, soup, keyword: str) -> bool:
        """Return whether the page really belongs to ``keyword``.

        A page with no card whose title mentions any meaningful word of the
        query is the board's default listing, not a result for that query.
        """
        tokens = [token for token in _fold(keyword).split() if len(token) > 2]
        if not tokens:
            return True
        for card in soup.select("div.job-item"):
            title = card.select_one("h2.title a")
            if title is None:
                continue
            folded = _fold(title.get_text(" ", strip=True))
            if any(token in folded for token in tokens):
                return True
        return False

    def _parse_card(self, card) -> Optional[Job]:
        link = card.select_one("h2.title a")
        if link is None or not link.get("href"):
            return None

        title = link.get_text(" ", strip=True)
        url = urljoin(BASE_URL, link["href"])
        if not title or not url:
            return None

        metas = card.select("h3.meta")
        company = ""
        location = ""
        posted_date = None
        if metas:
            location_link = metas[0].find("a")
            location = (
                location_link.get_text(" ", strip=True) if location_link else ""
            )
            company = metas[0].get_text(" ", strip=True)
            if location:
                company = company.replace(location, "").strip(" ,")
        if len(metas) > 1:
            posted_date = parse_date(metas[1].get_text(" ", strip=True))

        description = ""
        paragraph = card.select_one("p.description")
        if paragraph is not None:
            description = paragraph.get_text(" ", strip=True)
            description = re.sub(r"\s*Ver m[aá]s\s*$", "", description).strip()

        return Job(
            title=title,
            company=company or "Sin especificar",
            location=location or "Chile",
            remote=False,
            url=url,
            description=description[:3000],
            source="chiletrabajos",
            posted_date=posted_date,
        )

    def _enrich_descriptions(self, jobs: list[Job]) -> None:
        """Fetch the full description for the first few cards."""
        for job in jobs[:MAX_DETAIL_FETCHES]:
            try:
                response = self.http.request("GET", job.url, headers=HEADERS)
            except Exception:
                continue
            soup = BeautifulSoup(response.text, "html.parser")
            paragraph = soup.select_one(
                "div.job-item.detalle div.p-x-3 p.mb-0"
            )
            if paragraph is None:
                continue
            text = paragraph.get_text("\n", strip=True)
            if text:
                job.description = text[:4000]
