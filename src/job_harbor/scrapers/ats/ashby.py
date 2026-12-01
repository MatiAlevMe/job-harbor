"""Ashby job board adapter."""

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

API_URL = "https://api.ashbyhq.com/posting-api/job-board/{slug}"


class AshbyAdapter(ATSAdapter):
    ats = "ashby"
    hosts = ("api.ashbyhq.com",)

    def fetch_jobs(self, company: Company, limit: int = 15) -> list[Job]:
        data = self.http.get_json(API_URL.format(slug=company.slug))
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
        if entry.get("isListed") is False:
            return None

        title = str(entry.get("title") or "").strip()
        url = str(entry.get("jobUrl") or "").strip()
        if not title or not url:
            return None

        location = str(entry.get("location") or "").strip()
        workplace = str(entry.get("workplaceType") or "").strip()
        description = join_description(
            title,
            company.name,
            location,
            workplace,
            entry.get("descriptionPlain"),
        )
        posted = iso_date(entry.get("publishedAt"))

        return Job(
            title=title,
            company=company.name,
            location=location or "Sin especificar",
            remote=detect_remote(location, workplace, entry.get("isRemote")),
            url=url,
            description=description,
            source=self.ats,
            posted_date=posted,
        )
