"""Cross-source job deduplication."""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from ..model import Job

TRACKING_PARAMS = {
    "refid",
    "trackingid",
    "position",
    "pagenum",
    "trk",
    "originalsubdomain",
    "gh_src",
    "lever-source",
    "lever-origin",
    "source",
}


def _is_tracking_param(key: str) -> bool:
    name = (key or "").strip().lower()
    return name.startswith("utm_") or name in TRACKING_PARAMS


def canonical_url(url: str) -> str:
    """Strip tracking parameters and fragments from a job URL."""
    raw = (url or "").strip()
    if not raw:
        return ""
    parts = urlsplit(raw)
    query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not _is_tracking_param(key)
    ]
    path = parts.path
    if path not in ("", "/") and path.endswith("/"):
        path = path.rstrip("/")
    return urlunsplit(
        (
            parts.scheme.lower(),
            parts.netloc.lower(),
            path,
            urlencode(query, doseq=True),
            "",
        )
    )


def _normalize(value: str) -> str:
    text = unicodedata.normalize("NFKD", value or "")
    text = text.encode("ascii", "ignore").decode("ascii")
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return " ".join(text.split())


def job_key(job: Job) -> str:
    return "|".join(
        [
            _normalize(job.company),
            _normalize(job.title),
            _normalize(job.location),
        ]
    )


def _merge_sources(left: str, right: str) -> str:
    sources = {item for item in (left or "").split("+") if item}
    sources.update(item for item in (right or "").split("+") if item)
    return "+".join(sorted(sources))


def _prefer(existing: Job, candidate: Job) -> Job:
    """Keep the richer description and merge the useful metadata."""
    primary, secondary = (
        (candidate, existing)
        if len(candidate.description or "") > len(existing.description or "")
        else (existing, candidate)
    )
    primary.source = _merge_sources(existing.source, candidate.source)
    primary.requirements = sorted(
        set(existing.requirements or []) | set(candidate.requirements or [])
    )
    if not primary.salary_range:
        primary.salary_range = secondary.salary_range
    if not primary.posted_date:
        primary.posted_date = secondary.posted_date
    if not primary.location:
        primary.location = secondary.location
    primary.remote = primary.remote or secondary.remote
    return primary


def dedupe_jobs(jobs: list[Job]) -> list[Job]:
    """Collapse jobs with the same company, title and location."""
    by_key: dict[str, int] = {}
    result: list[Job] = []

    for job in jobs:
        job.url = canonical_url(job.url)
        key = job_key(job)
        if key not in by_key:
            by_key[key] = len(result)
            result.append(job)
            continue

        index = by_key[key]
        result[index] = _prefer(result[index], job)

    return result
