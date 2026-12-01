"""Direct ATS sources: one scraper, five adapters, one private registry."""

from __future__ import annotations

from typing import Optional

from ..base import Scraper
from ...model import Job
from ...resilience import HttpClient, env_int
from .ashby import AshbyAdapter
from .base import ATSAdapter, Company, clean_html, detect_remote, iso_date
from .greenhouse import GreenhouseAdapter
from .lever import LeverAdapter
from .registry import (
    KNOWN_ATS,
    CompanyRegistryError,
    default_registry_path,
    load_companies,
    resolve_registry_path,
)
from .teamtailor import TeamtailorAdapter
from .workable import WorkableAdapter

ADAPTERS = {
    "greenhouse": GreenhouseAdapter,
    "lever": LeverAdapter,
    "ashby": AshbyAdapter,
    "workable": WorkableAdapter,
    "teamtailor": TeamtailorAdapter,
}

DEFAULT_PER_COMPANY_LIMIT = 10


def build_adapters(http: Optional[HttpClient] = None) -> dict[str, ATSAdapter]:
    return {name: factory(http) for name, factory in ADAPTERS.items()}


class ATSScraper(Scraper):
    """Query every enabled company in the registry.

    The per-company cap (``JOB_HARBOR_ATS_MAX_PER_COMPANY``, default 10) keeps
    large boards from flooding the run; the uniform ``limit`` argument of the
    scraper loop is ignored because it would starve companies that sort later.
    """

    def __init__(
        self,
        companies: list[Company],
        *,
        adapters: Optional[dict[str, ATSAdapter]] = None,
        http: Optional[HttpClient] = None,
        per_company_limit: Optional[int] = None,
    ):
        super().__init__(http=http)
        self.name = "ats"
        self.companies = [company for company in companies if company.enabled]
        self.adapters = adapters or build_adapters()
        if per_company_limit is None:
            per_company_limit = env_int(
                "JOB_HARBOR_ATS_MAX_PER_COMPANY", DEFAULT_PER_COMPANY_LIMIT
            )
        self.per_company_limit = max(1, int(per_company_limit))
        self.failures: list[tuple[Company, str]] = []

    def scrape(self, query: Optional[str] = None, limit: int = 0) -> list[Job]:
        self.failures = []
        jobs: list[Job] = []

        for company in sorted(
            self.companies, key=lambda item: (item.priority, item.name.casefold())
        ):
            adapter = self.adapters.get(company.ats)
            if adapter is None:
                self.failures.append((company, f"ATS sin adaptador: {company.ats}"))
                continue
            try:
                fetched = adapter.fetch_jobs(company, self.per_company_limit)
            except Exception as exc:  # noqa: BLE001 - one board must not abort the run
                self.failures.append((company, f"{type(exc).__name__}: {exc}"))
                continue
            jobs.extend(fetched)

        return jobs

    @property
    def watchlist(self) -> set[str]:
        return {
            company.name.strip().casefold()
            for company in self.companies
            if company.watchlist
        }


__all__ = [
    "ADAPTERS",
    "ATSAdapter",
    "ATSScraper",
    "AshbyAdapter",
    "Company",
    "CompanyRegistryError",
    "DEFAULT_PER_COMPANY_LIMIT",
    "GreenhouseAdapter",
    "KNOWN_ATS",
    "LeverAdapter",
    "TeamtailorAdapter",
    "WorkableAdapter",
    "build_adapters",
    "clean_html",
    "default_registry_path",
    "detect_remote",
    "iso_date",
    "load_companies",
    "resolve_registry_path",
]
