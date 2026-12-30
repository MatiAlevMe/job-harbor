"""Tests for Jooble error reporting."""

import os
import unittest

from job_harbor.scrapers.jooble import JoobleScraper


class FakeHttp:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)

    def post_json(self, url, payload, **kwargs):
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class JoobleErrorTest(unittest.TestCase):
    def setUp(self):
        self.previous = os.environ.get("JOOBLE_API_KEY")
        os.environ["JOOBLE_API_KEY"] = "test-key"

    def tearDown(self):
        if self.previous is None:
            os.environ.pop("JOOBLE_API_KEY", None)
        else:
            os.environ["JOOBLE_API_KEY"] = self.previous

    def test_reports_the_error_when_nothing_is_fetched(self):
        scraper = JoobleScraper(
            queries=["QA"], http=FakeHttp([RuntimeError("HTTP 401")])
        )

        with self.assertRaises(RuntimeError) as ctx:
            scraper.scrape(limit=5)

        self.assertIn("401", str(ctx.exception))

    def test_partial_failure_keeps_results(self):
        entry = {
            "id": "1",
            "title": "Backend Engineer",
            "link": "https://example.com/job",
            "company": "Empresa",
            "location": "Viña del Mar",
        }
        scraper = JoobleScraper(
            queries=["a", "b"],
            http=FakeHttp([RuntimeError("timeout"), {"jobs": [entry]}]),
        )

        jobs = scraper.scrape(limit=5)

        self.assertEqual(1, len(jobs))
        self.assertEqual("Backend Engineer", jobs[0].title)


if __name__ == "__main__":
    unittest.main()
