"""Tests for the Computrabajo scraper parsing and request shape."""

import datetime
import unittest
from pathlib import Path
from types import SimpleNamespace

from job_harbor.scrapers.computrabajo import (
    BASE_URL,
    ComputrabajoScraper,
    parse_relative_date,
    slugify,
)

FIXTURE = Path(__file__).parent / "fixtures" / "computrabajo" / "busqueda.html"
SEARCH_URL = "https://cl.computrabajo.com/trabajo-de-tecnologo-medico-en-valparaiso"


def load_fixture() -> str:
    return FIXTURE.read_text(encoding="utf-8")


class FakeHttp:
    def __init__(self, pages=None):
        self.pages = dict(pages or {})
        self.calls: list[tuple[str, str, dict]] = []

    def request(self, method: str, url: str, **kwargs):
        self.calls.append((method, url, kwargs.get("headers") or {}))
        page = self.pages.get(url)
        if isinstance(page, Exception):
            raise page
        if page is None:
            raise KeyError(url)
        return SimpleNamespace(text=page)


class SlugTest(unittest.TestCase):
    def test_strips_accents_and_punctuation(self):
        self.assertEqual("tecnologo-medico", slugify("Tecnólogo Médico"))
        self.assertEqual("vendedor-a", slugify("Vendedor/a"))
        self.assertEqual("venta-en-terreno", slugify("  Venta en terreno  "))

    def test_returns_empty_for_unusable_keywords(self):
        self.assertEqual("", slugify(""))
        self.assertEqual("", slugify("///"))


class RelativeDateTest(unittest.TestCase):
    TODAY = datetime.date(2026, 12, 29)

    def test_hours_count_as_today(self):
        self.assertEqual(
            "2026-12-29", parse_relative_date("Hace  2  horas", today=self.TODAY)
        )
        self.assertEqual(
            "2026-12-29", parse_relative_date("Hace 40 minutos", today=self.TODAY)
        )

    def test_days_weeks_and_months_are_subtracted(self):
        self.assertEqual(
            "2026-12-28", parse_relative_date("Ayer", today=self.TODAY)
        )
        self.assertEqual(
            "2026-12-26", parse_relative_date("Hace 3 días", today=self.TODAY)
        )
        self.assertEqual(
            "2026-12-15", parse_relative_date("Hace 2 semanas", today=self.TODAY)
        )
        self.assertEqual(
            "2026-11-29", parse_relative_date("Hace más de un mes", today=self.TODAY)
        )

    def test_unknown_text_returns_none(self):
        self.assertIsNone(parse_relative_date("", today=self.TODAY))
        self.assertIsNone(parse_relative_date("Publicado", today=self.TODAY))


class ScraperTest(unittest.TestCase):
    def setUp(self):
        self.page = load_fixture()

    def test_parses_cards_and_skips_empty_titles(self):
        http = FakeHttp({SEARCH_URL: self.page})
        scraper = ComputrabajoScraper(http=http, queries=["tecnólogo médico"])

        jobs = scraper.scrape(limit=5)

        self.assertEqual(3, len(jobs))
        first, second, third = jobs
        self.assertEqual("Vendedor de tienda", first.title)
        self.assertEqual("Comercial Aurora", first.company)
        self.assertEqual("Valparaíso, Valparaíso", first.location)
        self.assertEqual(
            f"{BASE_URL}/ofertas-de-trabajo/"
            "oferta-de-trabajo-de-vendedor-de-tienda-en-valparaiso-AAAA",
            first.url,
        )
        self.assertEqual("computrabajo", first.source)
        self.assertIn("Vendedor de tienda", first.description)
        self.assertIn("Comercial Aurora", first.description)
        self.assertFalse(first.remote)

        self.assertEqual("Ejecutivo/a de ventas", second.title)
        self.assertEqual("Servicios Andinos", second.company)
        self.assertEqual("Viña del Mar, Valparaíso", second.location)
        self.assertNotIn("4,2", second.company)

        self.assertEqual("Vendedor/a remoto para región", third.title)
        self.assertEqual("Importante empresa del sector", third.company)
        self.assertEqual("Quilpué, Valparaíso", third.location)
        self.assertTrue(third.remote)

    def test_parsed_dates_are_iso(self):
        http = FakeHttp({SEARCH_URL: self.page})
        jobs = ComputrabajoScraper(
            http=http, queries=["tecnólogo médico"]
        ).scrape(limit=5)

        for job in jobs:
            self.assertRegex(job.posted_date or "", r"^\d{4}-\d{2}-\d{2}$")

    def test_builds_the_region_search_url_and_sends_headers(self):
        http = FakeHttp({SEARCH_URL: self.page})
        scraper = ComputrabajoScraper(http=http, queries=["tecnólogo médico"])

        scraper.scrape(limit=5)

        self.assertEqual(1, len(http.calls))
        method, url, headers = http.calls[0]
        self.assertEqual("GET", method)
        self.assertEqual(SEARCH_URL, url)
        self.assertIn("Mozilla/5.0", headers["User-Agent"])
        self.assertEqual("es-CL,es;q=0.9", headers["Accept-Language"])

    def test_without_queries_makes_no_requests(self):
        http = FakeHttp({SEARCH_URL: self.page})
        scraper = ComputrabajoScraper(http=http)

        self.assertEqual([], scraper.scrape())
        self.assertEqual([], http.calls)

    def test_respects_the_limit(self):
        http = FakeHttp({SEARCH_URL: self.page})
        scraper = ComputrabajoScraper(http=http, queries=["tecnólogo médico"])

        self.assertEqual(1, len(scraper.scrape(limit=1)))

    def test_dedupes_cards_across_queries(self):
        http = FakeHttp({SEARCH_URL: self.page})
        scraper = ComputrabajoScraper(
            http=http, queries=["tecnólogo médico", "vendedor"]
        )

        jobs = scraper.scrape(limit=10)

        self.assertEqual(3, len(jobs))
        self.assertEqual(2, len(http.calls))
        for _method, url, _headers in http.calls:
            self.assertTrue(
                url.startswith(f"{BASE_URL}/trabajo-de-"), url
            )
            self.assertNotIn("/_services/", url)
            self.assertNotIn("/Ajax/", url)

    def test_reports_a_query_without_usable_slug(self):
        http = FakeHttp({})
        scraper = ComputrabajoScraper(http=http, queries=["///"])

        with self.assertRaises(RuntimeError) as context:
            scraper.scrape()

        self.assertIn("query sin slug", str(context.exception))
        self.assertEqual([], http.calls)

    def test_reports_a_page_without_cards(self):
        http = FakeHttp({SEARCH_URL: "<html><body><div>otra cosa</div></body></html>"})
        scraper = ComputrabajoScraper(http=http, queries=["tecnólogo médico"])

        with self.assertRaises(RuntimeError) as context:
            scraper.scrape()

        self.assertIn("sin tarjetas", str(context.exception))

    def test_empty_results_page_is_not_an_error(self):
        empty = (
            "<html><body><p class=\"fs24\">"
            "¡Ups! Parece que no hay ofertas para el empleo que buscas."
            "</p></body></html>"
        )
        http = FakeHttp({SEARCH_URL: empty})
        scraper = ComputrabajoScraper(http=http, queries=["tecnólogo médico"])

        self.assertEqual([], scraper.scrape())

    def test_reports_the_error_when_every_query_fails(self):
        http = FakeHttp(
            {SEARCH_URL: RuntimeError("HTTP 403")}
        )
        scraper = ComputrabajoScraper(http=http, queries=["tecnólogo médico"])

        with self.assertRaises(RuntimeError) as context:
            scraper.scrape()

        self.assertIn("HTTP 403", str(context.exception))

    def test_keeps_offers_when_another_query_fails(self):
        http = FakeHttp(
            {
                SEARCH_URL: self.page,
                "https://cl.computrabajo.com/trabajo-de-vendedor-en-valparaiso": (
                    RuntimeError("HTTP 500")
                ),
            }
        )
        scraper = ComputrabajoScraper(
            http=http, queries=["tecnólogo médico", "vendedor"]
        )

        jobs = scraper.scrape(limit=10)

        self.assertEqual(3, len(jobs))


if __name__ == "__main__":
    unittest.main()
