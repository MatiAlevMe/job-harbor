"""Workable job board adapter."""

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

API_URL = "https://apply.workable.com/api/v1/widget/accounts/{slug}"


class WorkableAdapter(ATSAdapter):
    ats = "workable"
    hosts = ("apply.workable.com",)

    def fetch_jobs(self, company: Company, limit: int = 15) -> list[Job]:
        data = self.http.get_json(
            API_URL.format(slug=company.slug),
            params={"details": "true"},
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
        title = str(entry.get("title") or "").strip()
        url = str(entry.get("url") or "").strip()
        if not title or not url:
            return None

        location = self._location(entry)
        description = join_description(
            title,
            company.name,
            location,
            entry.get("department"),
            clean_html(entry.get("description")),
        )
        posted = iso_date(entry.get("published_on") or entry.get("created_at"))

        return Job(
            title=title,
            company=company.name,
            location=location or "Sin especificar",
            remote=detect_remote(location, flag=entry.get("telecommuting")),
            url=url,
            description=description,
            source=self.ats,
            posted_date=posted,
        )

    @staticmethod
    def _location(entry: dict) -> str:
        locations = entry.get("locations") or []
        if locations and isinstance(locations[0], dict):
            first = locations[0]
            parts = [first.get("city"), first.get("region"), first.get("country")]
            text = ", ".join(str(part) for part in parts if part)
            if text:
                return text
        parts = [entry.get("city"), entry.get("state"), entry.get("country")]
        return ", ".join(str(part) for part in parts if part)
