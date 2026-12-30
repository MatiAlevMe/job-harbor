"""Tests for the BNE scraper parsing and request shape."""

import json
import unittest
from pathlib import Path

from job_harbor.scrapers.bne import (
    DEFAULT_REGION,
    SEARCH_URL,
    BNEScraper,
    has_offer_list,
    is_remote,
    parse_offer_url,
    parse_offers,
)

FIXTURE = Path(__file__).parent / "fixtures" / "bne" / "busqueda.json"


def load_fixture() -> dict:
    with open(FIXTURE, encoding="utf-8") as handle:
        return json.load(handle)


class FakeHttp:
    """Return queued responses (dicts) or raise queued exceptions."""

    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.calls: list[tuple[str, dict, dict, dict]] = []

    def post_json(self, url: str, payload: dict, **kwargs):
        self.calls.append(
            (
                url,
                payload,
                kwargs.get("params") or {},
                kwargs.get("headers") or {},
            )
        )
        if not self.responses:
            return {}
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class ParserTest(unittest.TestCase):
    def test_parses_offers_from_the_content_key(self):
        entries = parse_offers(load_fixture())

        self.assertEqual(3, len(entries))
        self.assertEqual(900001, entries[0]["id"])

    def test_parses_offers_from_an_alternate_key(self):
        data = {"ofertas": [{"id": 1, "nombrePuesto": "Cargo"}]}

        self.assertEqual(1, len(parse_offers(data)))
        self.assertEqual([], parse_offers({}))
        self.assertEqual([], parse_offers(None))

    def test_builds_the_public_offer_url(self):
        self.assertEqual(
            "https://www.bne.gob.cl/ofertas/900001", parse_offer_url(900001)
        )

    def test_detects_a_payload_without_an_offer_list(self):
        self.assertTrue(has_offer_list({"content": []}))
        self.assertTrue(has_offer_list({"results": []}))
        self.assertFalse(has_offer_list({"items": []}))
        self.assertFalse(has_offer_list(None))

    def test_remote_uses_the_structured_modality(self):
        onsite = {
            "nombrePuesto": "Vendedor",
            "tipoTrabajo": {"nombre": "Presencial"},
            "descripcion": "No es remoto ni home office.",
        }
        remote = {"nombrePuesto": "Vendedor", "tipoTrabajo": {"nombre": "Teletrabajo"}}
        fallback = {"nombrePuesto": "Vendedor", "descripcion": "Trabajo remoto."}

        self.assertFalse(is_remote(onsite))
        self.assertTrue(is_remote(remote))
        self.assertTrue(is_remote(fallback))


class ScraperTest(unittest.TestCase):
    def setUp(self):
        self.fixture = load_fixture()

    def test_normalizes_offers_and_skips_incomplete_entries(self):
        http = FakeHttp([self.fixture])
        scraper = BNEScraper(http=http, queries=["vendedor"])

        jobs = scraper.scrape(limit=5)

        self.assertEqual(2, len(jobs))
        first, second = jobs
        self.assertEqual("Vendedor/a de tienda", first.title)
        self.assertEqual("Comercial Aurora Limitada", first.company)
        self.assertEqual("Valparaíso, Valparaíso", first.location)
        self.assertEqual("https://www.bne.gob.cl/ofertas/900001", first.url)
        self.assertEqual("2026-12-28", first.posted_date)
        self.assertEqual("bne", first.source)
        self.assertIsNone(first.salary_range)
        self.assertFalse(first.remote)
        self.assertIn("Manejo de caja", first.description)
        self.assertNotIn("\n", first.description)

        self.assertEqual("Servicios Andinos SpA", second.company)
        self.assertEqual("Viña del Mar, Valparaíso", second.location)
        self.assertEqual("$700.000 - $900.000", second.salary_range)
        self.assertTrue(second.remote)

    def test_sends_text_and_default_region_once_per_query(self):
        http = FakeHttp([self.fixture])
        scraper = BNEScraper(http=http, queries=["vendedor"])

        scraper.scrape(limit=5)

        self.assertEqual(1, len(http.calls))
        url, payload, params, headers = http.calls[0]
        self.assertEqual(SEARCH_URL, url)
        self.assertEqual({"texto": "vendedor", "idsRegion": [DEFAULT_REGION]}, payload)
        self.assertEqual({"page": 0, "size": 5}, params)
        self.assertIn("Mozilla/5.0", headers["User-Agent"])
        self.assertEqual("application/json, text/plain, */*", headers["Accept"])

    def test_region_comes_from_config(self):
        http = FakeHttp([self.fixture])
        scraper = BNEScraper(http=http, queries=["vendedor"], region=13)

        scraper.scrape(limit=5)

        self.assertEqual(13, scraper.region)
        self.assertEqual([13], http.calls[0][1]["idsRegion"])

    def test_without_queries_makes_no_requests(self):
        http = FakeHttp([self.fixture])
        scraper = BNEScraper(http=http)

        self.assertEqual([], scraper.scrape())
        self.assertEqual([], http.calls)

    def test_respects_the_limit(self):
        http = FakeHttp([self.fixture])
        scraper = BNEScraper(http=http, queries=["vendedor"])

        self.assertEqual(1, len(scraper.scrape(limit=1)))

    def test_dedupes_offers_across_queries(self):
        http = FakeHttp([self.fixture, self.fixture])
        scraper = BNEScraper(http=http, queries=["vendedor", "cajero"])

        jobs = scraper.scrape(limit=10)

        self.assertEqual(2, len(jobs))
        self.assertEqual(2, len(http.calls))

    def test_reports_the_error_when_every_query_fails(self):
        http = FakeHttp([RuntimeError("HTTP 503")])
        scraper = BNEScraper(http=http, queries=["vendedor"])

        with self.assertRaises(RuntimeError) as context:
            scraper.scrape()

        self.assertIn("HTTP 503", str(context.exception))

    def test_keeps_offers_when_another_query_fails(self):
        http = FakeHttp([RuntimeError("HTTP 503"), self.fixture])
        scraper = BNEScraper(http=http, queries=["vendedor", "cajero"])

        jobs = scraper.scrape(limit=10)

        self.assertEqual(2, len(jobs))

    def test_reports_a_payload_without_an_offer_list(self):
        http = FakeHttp([{"items": []}])
        scraper = BNEScraper(http=http, queries=["vendedor"])

        with self.assertRaises(RuntimeError) as context:
            scraper.scrape()

        self.assertIn("sin lista de ofertas", str(context.exception))

    def test_treats_an_empty_offer_list_as_success(self):
        http = FakeHttp([{"content": []}])
        scraper = BNEScraper(http=http, queries=["vendedor"])

        self.assertEqual([], scraper.scrape())

    def test_caps_the_page_size_at_100(self):
        http = FakeHttp([{"content": []}])
        scraper = BNEScraper(http=http, queries=["vendedor"])

        scraper.scrape(limit=500)

        self.assertEqual({"page": 0, "size": 100}, http.calls[0][2])

    def test_tolerates_missing_company_location_and_salary(self):
        entry = {"id": 900009, "nombrePuesto": "Vendedor sin empresa"}
        http = FakeHttp([{"content": [entry]}])
        scraper = BNEScraper(http=http, queries=["vendedor"])

        job = scraper.scrape(limit=1)[0]

        self.assertEqual("Sin especificar", job.company)
        self.assertEqual("Chile", job.location)
        self.assertIsNone(job.salary_range)
        self.assertIsNone(job.posted_date)

    def test_reads_a_nested_salary_and_validates_the_date(self):
        entry = {
            "id": 900010,
            "nombrePuesto": "Vendedor",
            "rangoSalarial": {"nombre": "$700.000"},
            "fechaPublicacion": "28-12-2026",
        }
        http = FakeHttp([{"content": [entry]}])
        scraper = BNEScraper(http=http, queries=["vendedor"])

        job = scraper.scrape(limit=1)[0]

        self.assertEqual("$700.000", job.salary_range)
        self.assertIsNone(job.posted_date)


if __name__ == "__main__":
    unittest.main()
