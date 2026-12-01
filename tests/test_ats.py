import json
import tempfile
import unittest
from pathlib import Path

from job_harbor.matcher.dedupe import dedupe_jobs
from job_harbor.model import Job
from job_harbor.scrapers.ats import (
    ATSScraper,
    AshbyAdapter,
    Company,
    CompanyRegistryError,
    GreenhouseAdapter,
    LeverAdapter,
    TeamtailorAdapter,
    WorkableAdapter,
    load_companies,
)
from job_harbor.scrapers.ats.base import detect_remote, is_tech_title

FIXTURES = Path(__file__).parent / "fixtures" / "ats"


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _json(name: str):
    return json.loads(_fixture(name))


class FakeResponse:
    def __init__(self, payload=None, content: bytes = b""):
        self._payload = payload
        self.content = content

    def json(self):
        return self._payload


class FakeHttp:
    def __init__(self, payloads):
        self.payloads = payloads
        self.calls = []

    def get_json(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.payloads[url]

    def request(self, method, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.payloads[url]


def _company(ats="greenhouse", slug="acme", name="Acme", **kwargs):
    return Company(name=name, ats=ats, slug=slug, **kwargs)


class BaseHelpersTest(unittest.TestCase):
    def test_home_based_location_is_remote(self):
        self.assertTrue(detect_remote("Home based - EMEA"))
        self.assertTrue(detect_remote("Home based - Worldwide"))

    def test_hybrid_location_is_not_remote(self):
        self.assertFalse(detect_remote("Hybrid - Santiago"))

    def test_tech_title_filter(self):
        self.assertTrue(is_tech_title("Backend Engineer"))
        self.assertTrue(is_tech_title("QA Automation"))
        self.assertFalse(is_tech_title("Accountant"))


class RegistryTest(unittest.TestCase):
    def _write(self, text: str) -> str:
        handle = tempfile.NamedTemporaryFile(
            "w", suffix=".yaml", delete=False, encoding="utf-8"
        )
        handle.write(text)
        handle.close()
        self.addCleanup(Path(handle.name).unlink, missing_ok=True)
        return handle.name

    def test_loads_sorts_and_keeps_flags(self):
        path = self._write(
            """
companies:
  - name: Globex
    ats: lever
    slug: globex
    priority: 2
  - name: Acme
    ats: greenhouse
    slug: acme
    priority: 1
    watchlist: true
  - name: Disabled
    ats: ashby
    slug: disabled
    enabled: false
"""
        )

        companies = load_companies(path)

        self.assertEqual([c.name for c in companies], ["Acme", "Globex", "Disabled"])
        self.assertTrue(companies[0].watchlist)
        self.assertTrue(companies[0].enabled)
        self.assertFalse(companies[2].enabled)

    def test_missing_explicit_path_fails(self):
        with self.assertRaises(CompanyRegistryError):
            load_companies(str(FIXTURES / "does-not-exist.yaml"))

    def test_unknown_ats_fails(self):
        path = self._write(
            """
companies:
  - name: Acme
    ats: workday
    slug: acme
"""
        )

        with self.assertRaises(CompanyRegistryError):
            load_companies(path)

    def test_duplicate_company_fails(self):
        path = self._write(
            """
companies:
  - name: Acme
    ats: greenhouse
    slug: acme
  - name: Acme Duplicate
    ats: greenhouse
    slug: acme
"""
        )

        with self.assertRaises(CompanyRegistryError):
            load_companies(path)

    def test_missing_required_field_fails(self):
        path = self._write(
            """
companies:
  - name: Acme
    ats: greenhouse
"""
        )

        with self.assertRaises(CompanyRegistryError):
            load_companies(path)


class GreenhouseTest(unittest.TestCase):
    def setUp(self):
        self.data = _json("greenhouse_jobs.json")
        url = "https://boards-api.greenhouse.io/v1/boards/acme/jobs"
        self.adapter = GreenhouseAdapter(
            http=FakeHttp({url: self.data})
        )
        self.company = _company()

    def test_fetch_jobs_skips_invalid_and_requests_content(self):
        jobs = self.adapter.fetch_jobs(self.company)

        self.assertEqual(len(jobs), 2)
        self.assertEqual(
            self.adapter.http.calls[0][1]["params"], {"content": "true"}
        )

    def test_fetch_jobs_filters_non_tech_titles(self):
        jobs = self.adapter.fetch_jobs(self.company)

        self.assertNotIn("Accountant", [job.title for job in jobs])

    def test_parse_job_decodes_html_and_location(self):
        job = self.adapter.parse_job(self.data["jobs"][0], self.company)

        self.assertEqual(job.title, "Backend Engineer")
        self.assertEqual(job.company, "Acme")
        self.assertEqual(job.location, "Remote - Worldwide")
        self.assertTrue(job.remote)
        self.assertIn("Python", job.description)
        self.assertNotIn("<p>", job.description)
        self.assertEqual(job.posted_date, "2026-11-30")
        self.assertEqual(job.source, "greenhouse")

    def test_parse_job_marks_onsite(self):
        job = self.adapter.parse_job(self.data["jobs"][1], self.company)

        self.assertEqual(job.location, "Berlin, Germany")
        self.assertFalse(job.remote)

    def test_parse_job_requires_title_and_url(self):
        self.assertIsNone(
            self.adapter.parse_job(self.data["jobs"][3], self.company)
        )


class LeverTest(unittest.TestCase):
    def setUp(self):
        self.data = _json("lever_postings.json")
        url = "https://api.lever.co/v0/postings/globex"
        self.adapter = LeverAdapter(http=FakeHttp({url: self.data}))
        self.company = _company(ats="lever", slug="globex", name="Globex")

    def test_fetch_jobs_uses_json_mode(self):
        jobs = self.adapter.fetch_jobs(self.company)

        self.assertEqual(len(jobs), 2)
        self.assertEqual(self.adapter.http.calls[0][1]["params"], {"mode": "json"})

    def test_parse_remote_job(self):
        job = self.adapter.parse_job(self.data[0], self.company)

        self.assertEqual(job.title, "Software Engineer")
        self.assertEqual(job.location, "LATAM")
        self.assertTrue(job.remote)
        self.assertEqual(job.posted_date, "2026-11-30")
        self.assertIn("Python services", job.description)

    def test_parse_hybrid_job_is_not_remote(self):
        job = self.adapter.parse_job(self.data[1], self.company)

        self.assertEqual(job.location, "Santiago, Chile")
        self.assertFalse(job.remote)


class AshbyTest(unittest.TestCase):
    def setUp(self):
        self.data = _json("ashby_jobs.json")
        url = "https://api.ashbyhq.com/posting-api/job-board/initech"
        self.adapter = AshbyAdapter(http=FakeHttp({url: self.data}))
        self.company = _company(ats="ashby", slug="initech", name="Initech")

    def test_fetch_jobs_skips_unlisted(self):
        jobs = self.adapter.fetch_jobs(self.company)

        self.assertEqual(len(jobs), 2)
        self.assertNotIn("Unlisted Role", [job.title for job in jobs])

    def test_parse_job_uses_is_remote(self):
        job = self.adapter.parse_job(self.data["jobs"][0], self.company)

        self.assertEqual(job.title, "Senior Backend Engineer")
        self.assertTrue(job.remote)
        self.assertEqual(job.posted_date, "2026-11-28")
        self.assertIn("FastAPI", job.description)


class WorkableTest(unittest.TestCase):
    def setUp(self):
        self.data = _json("workable_account.json")
        url = "https://apply.workable.com/api/v1/widget/accounts/umbrella"
        self.adapter = WorkableAdapter(http=FakeHttp({url: self.data}))
        self.company = _company(
            ats="workable", slug="umbrella", name="Umbrella Labs"
        )

    def test_fetch_jobs_requests_details(self):
        jobs = self.adapter.fetch_jobs(self.company)

        self.assertEqual(len(jobs), 2)
        self.assertEqual(
            self.adapter.http.calls[0][1]["params"], {"details": "true"}
        )

    def test_parse_job_builds_location_and_remote(self):
        job = self.adapter.parse_job(self.data["jobs"][0], self.company)

        self.assertEqual(job.title, "Full Stack Developer")
        self.assertEqual(job.location, "Santiago, Region Metropolitana, Chile")
        self.assertTrue(job.remote)
        self.assertEqual(job.posted_date, "2026-11-27")
        self.assertIn("Django", job.description)

    def test_parse_onsite_job(self):
        job = self.adapter.parse_job(self.data["jobs"][1], self.company)

        self.assertEqual(job.location, "Athens, Attica, Greece")
        self.assertFalse(job.remote)


class TeamtailorTest(unittest.TestCase):
    def setUp(self):
        content = _fixture("teamtailor_jobs.rss").encode("utf-8")
        url = "https://umbrella.teamtailor.com/jobs.rss"
        self.adapter = TeamtailorAdapter(
            http=FakeHttp({url: FakeResponse(content=content)})
        )
        self.company = _company(
            ats="teamtailor", slug="umbrella", name="Umbrella Labs"
        )

    def test_fetch_jobs_parses_rss_and_skips_broken_items(self):
        jobs = self.adapter.fetch_jobs(self.company)

        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[0].title, "Senior Data Engineer")

    def test_parse_job_reads_remote_status_and_locations(self):
        content = _fixture("teamtailor_jobs.rss").encode("utf-8")
        import xml.etree.ElementTree as ET

        root = ET.fromstring(content)
        items = root.findall("./channel/item")

        remote_job = self.adapter.parse_job(items[0], self.company)
        onsite_job = self.adapter.parse_job(items[1], self.company)

        self.assertTrue(remote_job.remote)
        self.assertEqual(remote_job.location, "Santiago, Chile")
        self.assertEqual(remote_job.posted_date, "2026-11-30")
        self.assertFalse(onsite_job.remote)
        self.assertEqual(onsite_job.location, "Malmö, Sweden")


class _FakeAdapter:
    def __init__(self, jobs=None, error=None):
        self.jobs = jobs or []
        self.error = error
        self.calls = []

    def fetch_jobs(self, company, limit=15):
        self.calls.append((company.slug, limit))
        if self.error:
            raise self.error
        return self.jobs


class ATSScraperTest(unittest.TestCase):
    def test_one_failing_board_does_not_abort_the_rest(self):
        good = _FakeAdapter(jobs=[Job(title="A", company="Acme", location="Remote")])
        bad = _FakeAdapter(error=RuntimeError("boom"))
        companies = [
            _company(slug="acme", name="Acme", priority=1),
            _company(ats="lever", slug="globex", name="Globex", priority=2),
        ]
        scraper = ATSScraper(
            companies,
            adapters={"greenhouse": good, "lever": bad},
        )

        jobs = scraper.scrape()

        self.assertEqual(len(jobs), 1)
        self.assertEqual(len(scraper.failures), 1)
        self.assertEqual(scraper.failures[0][0].slug, "globex")

    def test_disabled_companies_are_not_queried(self):
        adapter = _FakeAdapter(jobs=[Job(title="A", company="Acme", location="Remote")])
        companies = [
            _company(slug="acme", name="Acme", enabled=True),
            _company(slug="off", name="Off", enabled=False),
        ]
        scraper = ATSScraper(companies, adapters={"greenhouse": adapter})

        scraper.scrape()

        self.assertEqual([call[0] for call in adapter.calls], ["acme"])

    def test_watchlist_only_contains_flagged_companies(self):
        companies = [
            _company(slug="acme", name="Acme", watchlist=True),
            _company(slug="globex", name="Globex", watchlist=False),
        ]
        scraper = ATSScraper(
            companies, adapters={"greenhouse": _FakeAdapter()}
        )

        self.assertEqual(scraper.watchlist, {"acme"})


class CrossSourceDedupeTest(unittest.TestCase):
    def test_ats_and_aggregator_merge_sources(self):
        ats_job = Job(
            title="Backend Engineer",
            company="Acme",
            location="Remote - Worldwide",
            url="https://boards.greenhouse.io/acme/jobs/1",
            description="Descripción corta",
            source="greenhouse",
        )
        aggregator_job = Job(
            title="Backend Engineer",
            company="Acme",
            location="Remote - Worldwide",
            url="https://www.linkedin.com/jobs/view/1",
            description="Descripción más completa con requisitos y contexto",
            source="linkedin",
        )

        result = dedupe_jobs([ats_job, aggregator_job])

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].source, "greenhouse+linkedin")
        self.assertEqual(result[0].description, aggregator_job.description)


if __name__ == "__main__":
    unittest.main()
