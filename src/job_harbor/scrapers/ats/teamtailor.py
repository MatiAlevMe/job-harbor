"""Teamtailor job board adapter (RSS feed)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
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

FEED_URL = "https://{slug}.teamtailor.com/jobs.rss"
TT_NS = "{https://teamtailor.com/locations}"


class TeamtailorAdapter(ATSAdapter):
    ats = "teamtailor"
    hosts = ("teamtailor.com",)

    def fetch_jobs(self, company: Company, limit: int = 15) -> list[Job]:
        response = self.http.request("GET", FEED_URL.format(slug=company.slug))
        root = ET.fromstring(response.content)
        jobs: list[Job] = []
        for item in root.findall("./channel/item"):
            if len(jobs) >= max(0, limit):
                break
            if not is_tech_title(item.findtext("title") or ""):
                continue
            job = self.parse_job(item, company)
            if job:
                jobs.append(job)
        return jobs

    def parse_job(self, item: ET.Element, company: Company) -> Optional[Job]:
        title = (item.findtext("title") or "").strip()
        url = (item.findtext("link") or "").strip()
        if not title or not url:
            return None

        location = self._location(item)
        remote_status = (item.findtext("remoteStatus") or "").strip().lower()
        remote = detect_remote(
            location,
            remote_status,
            flag=True if remote_status == "remote" else None,
        )
        description = join_description(
            title,
            company.name,
            location,
            clean_html(item.findtext("description")),
        )
        posted = iso_date(item.findtext("pubDate"))

        return Job(
            title=title,
            company=company.name,
            location=location or "Sin especificar",
            remote=remote,
            url=url,
            description=description,
            source=self.ats,
            posted_date=posted,
        )

    @staticmethod
    def _location(item: ET.Element) -> str:
        locations = item.findall(f"./{TT_NS}locations/{TT_NS}location")
        parts: list[str] = []
        for location in locations:
            city = (location.findtext(f"{TT_NS}city") or "").strip()
            country = (location.findtext(f"{TT_NS}country") or "").strip()
            text = ", ".join(part for part in (city, country) if part)
            if text and text not in parts:
                parts.append(text)
        return " / ".join(parts)
