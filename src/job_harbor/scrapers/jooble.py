"""Jooble scraper — uses the public API (free API key required)."""

import os
import re
from typing import Optional

from .base import Scraper
from ..model import Job


API_URL = "https://cl.jooble.org/api/{}"

SEARCH_QUERIES = [
    "full stack developer",
    "QA automation engineer",
    "backend engineer",
    "software engineer",
    "Python developer",
    "Ruby on Rails developer",
    "data scientist",
    "devops engineer",
    "frontend developer",
]

NON_TECH_TITLE_WORDS = [
    "writer", "writing", "content", "copywriter", "editor",
    "sales", "marketing", "hr", "recruiter",
    "customer support", "medical", "nurse", "teacher",
    "accountant", "finance", "legal", "driver", "delivery",
]


class JoobleScraper(Scraper):
    def __init__(
        self,
        headless: bool = True,
        http=None,
        queries: Optional[list[str]] = None,
        exclude_title_words: Optional[list[str]] = None,
    ):
        super().__init__(headless=headless, http=http)
        self.queries = list(SEARCH_QUERIES) if queries is None else list(queries)
        self.exclude_title_words = (
            list(NON_TECH_TITLE_WORDS)
            if exclude_title_words is None
            else list(exclude_title_words)
        )

    def scrape(self, query: Optional[str] = None, limit: int = 20) -> list[Job]:
        api_key = os.environ.get("JOOBLE_API_KEY", "")
        if not api_key:
            return []

        jobs: list[Job] = []
        seen_ids: set[str] = set()

        queries = [query] if query else self.queries
        per_query = max(3, limit // len(queries) + 1) if not query else limit

        errors: list[str] = []
        for q in queries:
            if len(jobs) >= limit:
                break
            try:
                data = self.http.post_json(
                    API_URL.format(api_key),
                    {"keywords": q, "location": ""},
                )
                raw = data.get("jobs", [])

                collected = 0
                for entry in raw:
                    if collected >= per_query or len(jobs) >= limit:
                        break
                    job_id = str(entry.get("id", ""))
                    if job_id in seen_ids:
                        continue
                    seen_ids.add(job_id)

                    job = self._parse_job(entry)
                    if job:
                        jobs.append(job)
                        collected += 1

            except Exception as exc:  # noqa: BLE001 - source errors are reported by the caller
                errors.append(str(exc)[:160])
                continue

        if not jobs and errors:
            raise RuntimeError(
                "Jooble no devolvió ofertas: " + "; ".join(errors[:2])
            )
        return jobs

    def _parse_job(self, entry: dict) -> Optional[Job]:
        title = (entry.get("title") or "").strip()
        company = (entry.get("company") or "").strip()
        link = (entry.get("link") or "").strip()
        location = (entry.get("location") or "").strip()
        salary = (entry.get("salary") or "").strip()
        snippet = (entry.get("snippet") or "").strip()
        source = (entry.get("source") or "").strip()
        job_type = (entry.get("type") or "").strip()

        if not title or not link:
            return None

        title_lower = title.lower()
        if any(w in title_lower for w in self.exclude_title_words):
            return None

        remote = "remote" in location.lower() or "remoto" in location.lower()
        if not remote:
            remote = "remote" in title_lower or "remoto" in title_lower

        # Clean HTML from snippet
        clean_desc = re.sub(r'<[^>]+>', '', snippet)
        clean_desc = clean_desc.replace('&nbsp;', ' ').replace('\r', ' ').strip()
        combined_desc = f"{title} {company} {source} {clean_desc}".strip()

        posted_date = (entry.get("updated") or "").strip()[:10]

        return Job(
            title=title,
            company=company or "Sin especificar",
            location=location or "Sin especificar",
            remote=remote,
            url=link,
            description=combined_desc[:3000],
            source="jooble",
            salary_range=salary,
            posted_date=posted_date or None,
        )
