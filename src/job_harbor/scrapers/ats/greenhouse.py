"""Greenhouse job board adapter."""

from __future__ import annotations

from typing import Optional

from ...model import Job
from .base import (
    ATSAdapter,
    Company,
    clean_html,
    detect_remote,
    iso_date,
    is_tech_title,
    join_description,
)

API_URL = "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"


class GreenhouseAdapter(ATSAdapter):
    ats = "greenhouse"
    hosts = ("boards-api.greenhouse.io",)

    def fetch_jobs(self, company: Company, limit: int = 15) -> list[Job]:
        data = self.http.get_json(
            API_URL.format(slug=company.slug),
            params={"content": "true"},
        )
        jobs: list[Job] = []
        for entry in data.get("jobs") or []:
            if len(jobs) >= max(0, limit):
                break
            if not is_tech_title(str(entry.get("title") or "")):
                continue
            job = self.parse_job(entry, company)
            if job:
                jobs.append(job)
        return jobs

    def parse_job(self, entry: dict, company: Company) -> Optional[Job]:
        title = clean_html(entry.get("title"))
        url = str(entry.get("absolute_url") or "").strip()
        if not title or not url:
            return None

        location = clean_html((entry.get("location") or {}).get("name"))
        content = clean_html(entry.get("content"))
        description = join_description(title, company.name, location, content)
        posted = iso_date(entry.get("updated_at") or entry.get("first_published"))

        return Job(
            title=title,
            company=company.name,
            location=location or "Sin especificar",
            remote=detect_remote(location),
            url=url,
            description=description,
            source=self.ats,
            posted_date=posted,
        )
