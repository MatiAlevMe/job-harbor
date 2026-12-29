"""LinkedIn scraper — uses the public guest jobs search API (no auth required).

Searches Chile and Remote locations for tech roles. Parses the HTML
search results for job title, company, location and URL. Optionally
fetches individual job detail pages for the full description.
"""

from typing import Optional

from bs4 import BeautifulSoup

from .base import Scraper
from ..model import Job


SEARCH_URL = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"

MAX_DETAIL_FETCHES = 15

QUERIES = [
    ("developer", "Chile"),
    ("engineer", "Chile"),
    ("qa automation", "Chile"),
    ("backend", "Chile"),
    ("full stack", "Chile"),
    ("developer", "Remote"),
    ("engineer", "Remote"),
    ("qa automation", "Remote"),
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "es-CL,es;q=0.9,en;q=0.8",
}

TECH_KEYWORDS = [
    "engineer", "developer", "programmer", "software",
    "full stack", "fullstack", "backend", "back-end", "frontend", "front-end",
    "devops", "data", "qa", "test", "automation", "python",
    "java", "javascript", "ruby", "rails", "react", "node",
    "cloud", "ml", "ai", "machine learning", "sdet",
]


class LinkedInScraper(Scraper):
    def __init__(
        self,
        headless: bool = True,
        http=None,
        queries: Optional[list[tuple[str, str]]] = None,
        title_keywords: Optional[list[str]] = None,
    ):
        super().__init__(headless=headless, http=http)
        pairs = QUERIES if queries is None else queries
        self.queries = [(str(query), str(location)) for query, location in pairs]
        self.title_keywords = (
            list(TECH_KEYWORDS) if title_keywords is None else list(title_keywords)
        )

    def scrape(self, query: Optional[str] = None, limit: int = 20) -> list[Job]:
        jobs: list[Job] = []
        seen_urls = set()

        search_specs = [(query, "Chile")] if query else self.queries

        for q, loc in search_specs:
            if len(jobs) >= limit:
                break
            try:
                page_jobs = self._search(q, loc, limit - len(jobs))
                for job in page_jobs:
                    if job.url not in seen_urls:
                        seen_urls.add(job.url)
                        jobs.append(job)
            except Exception:
                continue

        self._enrich_descriptions(jobs)
        return jobs[:limit]

    def _enrich_descriptions(self, jobs: list[Job]) -> None:
        """Fetch full descriptions from detail pages for better skill matching.

        LinkedIn search cards only expose title/company/location, so we
        fetch up to MAX_DETAIL_FETCHES detail pages to populate the
        description field used by the keyword matcher.
        """
        fetched = 0
        for job in jobs:
            if fetched >= MAX_DETAIL_FETCHES:
                break
            if job.description and len(job.description) > 200:
                continue
            desc = self._fetch_description(job.url)
            if desc:
                job.description = desc[:3000]
                fetched += 1

    def _fetch_description(self, url: str) -> Optional[str]:
        try:
            resp = self.http.request("GET", url, headers=HEADERS)
        except Exception:
            return None
        if resp.status_code in (401, 403, 429):
            # Blocked / rate-limited — the shared limiter already paced this.
            return None
        try:
            soup = BeautifulSoup(resp.text, "html.parser")

            # LinkedIn detail pages embed the real description in these
            # elements (most specific first)
            desc_el = soup.select_one(
                "div.show-more-less-html__markup, div.description__text, "
                "section.description, div.description"
            )
            if desc_el:
                text = desc_el.get_text(separator=" ", strip=True)
                if len(text) > 100:
                    return text

            # Fallback: main content section
            main = soup.select_one("article, .jobs-details")
            if main:
                text = main.get_text(separator=" ", strip=True)
                if len(text) > 100:
                    return text
            return None
        except Exception:
            return None

    def _search(self, query: str, location: str, limit: int) -> list[Job]:
        jobs: list[Job] = []
        start = 0
        is_remote_search = location.lower() == "remote"

        while len(jobs) < limit and start < 100:
            resp = self.http.request(
                "GET",
                SEARCH_URL,
                params={
                    "keywords": query,
                    "location": location,
                    "start": start,
                    "f_WT": 2 if is_remote_search else None,
                },
                headers=HEADERS,
            )

            soup = BeautifulSoup(resp.text, "html.parser")
            cards = soup.select("div.base-search-card")

            if not cards:
                break

            for card in cards:
                if len(jobs) >= limit:
                    break
                job = self._parse_card(card, is_remote_search)
                if job:
                    jobs.append(job)

            start += 25

        return jobs

    def _parse_card(self, card, is_remote_search: bool = False) -> Optional[Job]:
        title_el = card.select_one("h3.base-search-card__title")
        if not title_el:
            return None
        title = title_el.get_text(strip=True)
        if not title:
            return None

        company_el = card.select_one("h4.base-search-card__subtitle a")
        company = company_el.get_text(strip=True) if company_el else ""

        location_el = card.select_one("span.job-search-card__location")
        location = location_el.get_text(strip=True) if location_el else ""

        link_el = card.select_one("a.base-card__full-link")
        if not link_el:
            link_el = card.find("a", href=lambda h: h and "jobs/view/" in h)
        url = link_el["href"] if link_el and link_el.get("href") else ""
        if not url:
            return None

        title_lower = title.lower()
        if not any(k in title_lower for k in self.title_keywords):
            return None

        location_lower = location.lower()
        is_remote = (
            is_remote_search
            or "remoto" in location_lower
            or "remote" in location_lower
            or location_lower.strip() in ("worldwide", "anywhere", "global")
        )

        return Job(
            title=title,
            company=company or "Sin especificar",
            location=location or "Chile",
            remote=is_remote,
            url=url,
            description=f"{title} {company} {location}".strip()[:1000],
            source="linkedin",
        )
