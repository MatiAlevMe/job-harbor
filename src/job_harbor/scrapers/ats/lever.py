"""Lever job board adapter."""

from __future__ import annotations

from typing import Optional

from ...model import Job
from .base import (
    ATSAdapter,
    Company,
    detect_remote,
    iso_date,
    is_tech_title,
    join_description,
)

API_URL = "https://api.lever.co/v0/postings/{slug}"


class LeverAdapter(ATSAdapter):
    ats = "lever"
    hosts = ("api.lever.co",)

    def fetch_jobs(self, company: Company, limit: int = 15) -> list[Job]:
        data = self.http.get_json(
            API_URL.format(slug=company.slug),
            params={"mode": "json"},
        )
        if not isinstance(data, list):
            return []
        jobs: list[Job] = []
        for entry in data:
            if len(jobs) >= max(0, limit):
                break
            if not is_tech_title(str(entry.get("text") or "")):
                continue
            job = self.parse_job(entry, company)
            if job:
                jobs.append(job)
        return jobs

    def parse_job(self, entry: dict, company: Company) -> Optional[Job]:
        title = str(entry.get("text") or "").strip()
        url = str(entry.get("hostedUrl") or "").strip()
        if not title or not url:
            return None

        categories = entry.get("categories") or {}
        location = str(categories.get("location") or "").strip()
        workplace = str(entry.get("workplaceType") or "").strip()
        description = join_description(
            title,
            company.name,
            location,
            workplace,
            entry.get("descriptionPlain"),
            entry.get("additionalPlain"),
        )
        posted = iso_date(entry.get("createdAt"))

        return Job(
            title=title,
            company=company.name,
            location=location or "Sin especificar",
            remote=detect_remote(location, workplace),
            url=url,
            description=description,
            source=self.ats,
            posted_date=posted,
        )
