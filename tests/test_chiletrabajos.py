"""Tests for the Chiletrabajos scraper parsing and config wiring."""

import unittest
from types import SimpleNamespace

from job_harbor.scrapers.chiletrabajos import (
    ChiletrabajosScraper,
    parse_date,
)

SEARCH_HTML = """
<html><body>
<div class="job-item with-thumb destacado no-hover ">
  <div class="col-sm-12 px-0">
    <h2 class="title overflow-hidden">
      <a href="https://www.chiletrabajos.cl/trabajo/tecnologo-medico-3951466"
         class="font-weight-bold">TECNOLOGO MÉDICO OFTALMOLÓGICO</a>
    </h2>
    <h3 class="meta">Gruporetailspa, <a href="/ciudad/valparaiso.html">Valparaíso</a></h3>
    <h3 class="meta"><a href="#"><i class="far fa-calendar"></i> 17 de Diciembre de 2026</a></h3>
  </div>
  <div class="col-sm-12 px-0 mt-2">
    <p class="description">Buscamos tecnólogo médico con mención en oftalmología.
      <a href="#" class="ver-mas-btn">Ver más</a>
    </p>
  </div>
</div>
<div class="job-item with-thumb no-hover ">
  <div class="col-sm-12 px-0">
    <h2 class="title overflow-hidden">
      <a href="/trabajo/vendedora-la-esquina-3955228">Vendedora / Cajera</a>
    </h2>
    <h3 class="meta">La esquina, <a href="/ciudad/vina-del-mar.html">Viña del Mar</a></h3>
    <h3 class="meta"><a href="#"><i class="far fa-calendar"></i> 28 de  Diciembre de 2026</a></h3>
  </div>
  <div class="col-sm-12 px-0 mt-2">
    <p class="description">Atención al cliente y manejo de caja.</p>
  </div>
</div>
</body></html>
"""

ADJACENT_HTML = """
<html><body>
<div class="job-item with-thumb no-hover ">
  <div class="col-sm-12 px-0">
    <h2 class="title overflow-hidden">
      <a href="/trabajo/secretaria-laboratorio-clinico-3956111">Secretaria Laboratorio Clínico</a>
    </h2>
    <h3 class="meta">Laboratorio, <a href="/ciudad/vina-del-mar.html">Viña del Mar</a></h3>
  </div>
  <div class="col-sm-12 px-0 mt-2">
    <p class="description">Recepción de pacientes y agenda.</p>
  </div>
</div>
<div class="job-item with-thumb no-hover ">
  <div class="col-sm-12 px-0">
    <h2 class="title overflow-hidden">
      <a href="/trabajo/tecnologo-medico-laboratorio-3956112">TECNOLOGO MÉDICO LABORATORIO</a>
    </h2>
    <h3 class="meta">Laboratorio, <a href="/ciudad/valparaiso.html">Valparaíso</a></h3>
  </div>
  <div class="col-sm-12 px-0 mt-2">
    <p class="description">Mención en citodiagnóstico.</p>
  </div>
</div>
</body></html>
"""

DETAIL_HTML = """
<html><body>
<div class="job-item no-hover with-thumb pb-2 detalle">
  <div class="p-x-3 overflow-hidden">
    <div><p class="mb-0">Buscamos Tecnólogo/a Médico con mención en Oftalmología.<br/>
    Requisitos: título profesional y experiencia en ópticas de retail.</p></div>
  </div>
</div>
</body></html>
"""


class FakeHttp:
    def __init__(self, pages: dict[str, str]):
        self.pages = pages
        self.calls: list[tuple[str, dict]] = []

    def request(self, method: str, url: str, **kwargs):
        self.calls.append((url, kwargs.get("params") or {}))
        return SimpleNamespace(text=self.pages.get(url, ""))


class DateTest(unittest.TestCase):
    def test_parses_spanish_dates(self):
        self.assertEqual("2026-12-17", parse_date("17 de Diciembre de 2026"))
        self.assertEqual("2026-12-28", parse_date("28 de  Diciembre de 2026"))
        self.assertEqual("2026-07-01", parse_date("1 de julio de 2026"))

    def test_returns_none_for_unknown_text(self):
        self.assertIsNone(parse_date(""))
        self.assertIsNone(parse_date("Hace 2 días"))


class ScraperTest(unittest.TestCase):
    def test_parses_cards_and_enriches_descriptions(self):
        http = FakeHttp(
            {
                "https://www.chiletrabajos.cl/encuentra-un-empleo": SEARCH_HTML,
                "https://www.chiletrabajos.cl/trabajo/tecnologo-medico-3951466": DETAIL_HTML,
            }
        )
        scraper = ChiletrabajosScraper(
            http=http, queries=["tecnólogo médico"], region=1014
        )

        jobs = scraper.scrape(limit=5)

        self.assertEqual(2, len(jobs))
        first, second = jobs
        self.assertEqual("TECNOLOGO MÉDICO OFTALMOLÓGICO", first.title)
        self.assertEqual("Gruporetailspa", first.company)
        self.assertEqual("Valparaíso", first.location)
        self.assertEqual("2026-12-17", first.posted_date)
        self.assertIn("mención en Oftalmología", first.description)
        self.assertEqual("chiletrabajos", first.source)
        self.assertEqual("Vendedora / Cajera", second.title)
        self.assertEqual("Viña del Mar", second.location)
        self.assertEqual("2026-12-28", second.posted_date)
        self.assertEqual(
            {"2": "tecnólogo médico", "13": 1014}, http.calls[0][1]
        )

    def test_without_queries_makes_no_requests(self):
        http = FakeHttp({})
        scraper = ChiletrabajosScraper(http=http)

        self.assertEqual([], scraper.scrape())
        self.assertEqual([], http.calls)

    def test_discards_the_default_listing_when_the_query_has_no_offers(self):
        http = FakeHttp(
            {
                "https://www.chiletrabajos.cl/encuentra-un-empleo": SEARCH_HTML,
                "https://www.chiletrabajos.cl/trabajo/tecnologo-medico-3951466": DETAIL_HTML,
            }
        )
        scraper = ChiletrabajosScraper(
            http=http, queries=["histotecnología"], region=1014
        )

        jobs = scraper.scrape(limit=5)

        self.assertEqual([], jobs)
        self.assertEqual(1, len(http.calls))

    def test_keeps_the_page_when_a_title_mentions_the_query(self):
        http = FakeHttp(
            {"https://www.chiletrabajos.cl/encuentra-un-empleo": SEARCH_HTML}
        )
        scraper = ChiletrabajosScraper(http=http, queries=["tecnologo"])

        jobs = scraper.scrape(limit=5)

        self.assertEqual(2, len(jobs))

    def test_respects_the_limit(self):
        http = FakeHttp(
            {"https://www.chiletrabajos.cl/encuentra-un-empleo": SEARCH_HTML}
        )
        scraper = ChiletrabajosScraper(http=http, queries=["vendedora"])

        jobs = scraper.scrape(limit=1)

        self.assertEqual(1, len(jobs))

    def test_title_keywords_drop_adjacent_cards(self):
        http = FakeHttp(
            {"https://www.chiletrabajos.cl/encuentra-un-empleo": ADJACENT_HTML}
        )
        scraper = ChiletrabajosScraper(
            http=http,
            queries=["laboratorio clínico"],
            title_keywords=["tecnólogo"],
        )

        jobs = scraper.scrape(limit=5)

        self.assertEqual(1, len(jobs))
        self.assertIn("TECNOLOGO", jobs[0].title)

    def test_without_title_keywords_keeps_every_card(self):
        http = FakeHttp(
            {"https://www.chiletrabajos.cl/encuentra-un-empleo": ADJACENT_HTML}
        )
        scraper = ChiletrabajosScraper(http=http, queries=["laboratorio clínico"])

        jobs = scraper.scrape(limit=5)

        self.assertEqual(2, len(jobs))


if __name__ == "__main__":
    unittest.main()
