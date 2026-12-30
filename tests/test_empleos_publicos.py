"""Tests for the Empleos Públicos scraper: dataset parsing and ficha detail."""

import datetime
import tempfile
import unittest
from pathlib import Path

import yaml

from job_harbor.run_config import (
    DEFAULT_ENABLED,
    OPT_IN_SOURCES,
    SOURCE_ORDER,
    load_config,
)
from job_harbor.scrapers.empleos_publicos import (
    DATASET_URL,
    DEFAULT_REGION,
    FICHA_URL,
    EmpleosPublicosScraper,
    convocatoria_id,
    ficha_url,
    format_salary,
    has_convocatorias,
    is_open,
    matches_cargo,
    matches_region,
    parse_convocatorias,
    parse_meta,
    parse_sections,
)

FIXTURES = Path(__file__).parent / "fixtures" / "empleos_publicos"
TODAY = datetime.date(2026, 12, 30)


def load_dataset() -> str:
    return (FIXTURES / "convocatorias.csv").read_text(encoding="utf-8")


def load_ficha() -> str:
    return (FIXTURES / "ficha.html").read_text(encoding="utf-8")


class FakeResponse:
    def __init__(self, text: str = "", content: bytes = b""):
        self.text = text
        self.content = content if content else text.encode("utf-8")


class FakeHttp:
    """Return queued responses or raise queued exceptions, recording calls."""

    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.calls: list[tuple[str, str, dict]] = []

    def request(self, method: str, url: str, **kwargs):
        self.calls.append((method, url, kwargs.get("headers") or {}))
        if not self.responses:
            return FakeResponse()
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class ParserTest(unittest.TestCase):
    def test_reads_the_header_and_the_rows(self):
        fieldnames, rows = parse_convocatorias(load_dataset())

        self.assertIn("Cargo", fieldnames)
        self.assertEqual(5, len(rows))

    def test_strips_the_bom_and_reads_the_header(self):
        fieldnames, rows = parse_convocatorias("\ufeffCargo,Región del Cargo\nA,B\n")

        self.assertEqual(["Cargo", "Región del Cargo"], fieldnames)
        self.assertEqual(1, len(rows))

    def test_detects_a_changed_header(self):
        self.assertTrue(has_convocatorias(parse_convocatorias(load_dataset())[0]))
        self.assertFalse(has_convocatorias(["Cargo", "Región"]))
        self.assertFalse(has_convocatorias(None))

    def test_builds_the_ficha_url_from_the_id_column(self):
        _, rows = parse_convocatorias(load_dataset())

        self.assertEqual("900001", convocatoria_id(rows[0]))
        self.assertEqual(
            FICHA_URL.format(id="900001"), ficha_url(rows[0])
        )

    def test_builds_the_ficha_url_from_the_base_url_when_the_id_is_missing(self):
        row = {
            "URL Base": (
                "https://www.empleospublicos.cl/pub/convocatorias/"
                "convFicha.aspx?i=42&tipo=avisotrabajoficha"
            )
        }

        self.assertEqual("42", convocatoria_id(row))
        self.assertEqual(FICHA_URL.format(id="42"), ficha_url(row))

    def test_without_id_there_is_no_url(self):
        self.assertEqual("", convocatoria_id({}))
        self.assertEqual("", ficha_url({}))

    def test_open_window_includes_both_ends(self):
        row = {
            "Fecha Inicio Convocatoria": "2026-12-21",
            "Fecha Cierre Convocatoria": "2027-01-15 23:59:00",
        }
        at_start = datetime.date(2026, 12, 21)
        at_close = datetime.date(2027, 1, 15)

        self.assertTrue(is_open(row, TODAY))
        self.assertTrue(is_open(row, at_start))
        self.assertTrue(is_open(row, at_close))
        self.assertFalse(is_open(row, datetime.date(2026, 12, 20)))
        self.assertFalse(is_open(row, datetime.date(2027, 1, 16)))

    def test_invalid_dates_are_not_open(self):
        self.assertFalse(is_open({"Fecha Inicio Convocatoria": "28-12-2026"}))
        self.assertFalse(is_open({}))

    def test_region_matching_tolerates_the_prefix(self):
        row = {"Región del Cargo": "Valparaíso"}

        self.assertTrue(matches_region(row, DEFAULT_REGION))
        self.assertTrue(matches_region({"Región del Cargo": DEFAULT_REGION}, "Valparaíso"))
        self.assertFalse(
            matches_region({"Región del Cargo": "Región de Coquimbo"}, DEFAULT_REGION)
        )
        self.assertFalse(matches_region({}, DEFAULT_REGION))

    def test_cargo_matching_ignores_accents_and_case(self):
        row = {"Cargo": "Técnico en Enfermería en Radiodiagnóstico"}

        self.assertTrue(matches_cargo(row, ["tecnico"]))
        self.assertTrue(matches_cargo(row, ["RADIODIAGNOSTICO"]))
        self.assertFalse(matches_cargo(row, ["tecnologo"]))
        self.assertFalse(matches_cargo({}, ["tecnico"]))

    def test_formats_the_salary_as_chilean_currency(self):
        self.assertEqual("$740.558", format_salary(740558))
        self.assertEqual("$740.558", format_salary("740558"))
        self.assertEqual("$740.558", format_salary("$740.558"))
        self.assertIsNone(format_salary(""))
        self.assertIsNone(format_salary(None))

    def test_reads_the_ficha_meta_block(self):
        meta = parse_meta(load_ficha())

        self.assertEqual("Viña del Mar", meta["Ciudad"])
        self.assertEqual("$740.558", meta["Renta Bruta"])
        self.assertEqual("Región de Valparaíso", meta["Región"])

    def test_reads_the_ficha_sections(self):
        sections = parse_sections(load_ficha())

        self.assertIn("requisitos generales", sections)
        self.assertIn("título técnico", sections["requisitos generales"])
        self.assertIn("principales funciones", sections)
        self.assertIn("radiodiagnóstico", sections["principales funciones"])


class ScraperTest(unittest.TestCase):
    def setUp(self):
        self.dataset = load_dataset()
        self.ficha = load_ficha()

    def scraper(self, http, **kwargs):
        kwargs.setdefault("queries", ["tecnologo", "tecnico"])
        kwargs.setdefault("today", TODAY)
        return EmpleosPublicosScraper(http=http, **kwargs)

    def test_downloads_the_official_dataset_once(self):
        http = FakeHttp([FakeResponse(self.dataset), FakeResponse(self.ficha)])

        self.scraper(http).scrape(limit=1)

        method, url, headers = http.calls[0]
        self.assertEqual("GET", method)
        self.assertEqual(DATASET_URL, url)
        self.assertIn("Mozilla/5.0", headers["User-Agent"])

    def test_keeps_only_open_matches_in_the_region(self):
        http = FakeHttp(
            [
                FakeResponse(self.dataset),
                FakeResponse(self.ficha),
                FakeResponse(self.ficha),
            ]
        )

        jobs = self.scraper(http).scrape(limit=10)

        self.assertEqual(["900001", "900004"], [job.url.rsplit("=", 1)[1] for job in jobs])
        self.assertEqual("Técnico en Enfermería en Radiodiagnóstico", jobs[0].title)
        self.assertEqual("Hospital de Ejemplo", jobs[0].company)
        self.assertEqual("2026-12-21", jobs[0].posted_date)
        self.assertEqual("$740.558", jobs[0].salary_range)
        self.assertEqual("empleos_publicos", jobs[0].source)
        self.assertFalse(jobs[0].remote)
        self.assertEqual("$740.558", jobs[1].salary_range)

    def test_enriches_the_offer_with_the_ficha(self):
        http = FakeHttp([FakeResponse(self.dataset), FakeResponse(self.ficha)])

        job = self.scraper(http).scrape(limit=1)[0]

        self.assertEqual("Viña del Mar, Región de Valparaíso", job.location)
        self.assertIn("título técnico", job.description)
        self.assertIn("radiodiagnóstico", job.description)

    def test_skips_details_beyond_the_limit(self):
        http = FakeHttp([FakeResponse(self.dataset), FakeResponse(self.ficha)])

        jobs = self.scraper(http).scrape(limit=1)

        self.assertEqual(1, len(jobs))
        self.assertEqual(2, len(http.calls))

    def test_keeps_the_offer_when_the_ficha_fails(self):
        http = FakeHttp([FakeResponse(self.dataset), RuntimeError("HTTP 503")])

        jobs = self.scraper(http).scrape(limit=1)

        self.assertEqual(1, len(jobs))
        self.assertEqual("Región de Valparaíso", jobs[0].location)
        self.assertIn("Servicio de Salud Ficticio", jobs[0].description)

    def test_sorts_by_closing_date(self):
        dataset = (
            "ID Convocatoria,Cargo,Región del Cargo,"
            "Fecha Inicio Convocatoria,Fecha Cierre Convocatoria\n"
            "900101,Tecnólogo Médico de Laboratorio,Región de Valparaíso,"
            "2026-12-01,2027-02-01 23:59:00\n"
            "900102,Tecnólogo Médico de Imagenología,Región de Valparaíso,"
            "2026-12-01,2027-01-05 23:59:00\n"
        )
        http = FakeHttp(
            [
                FakeResponse(dataset),
                FakeResponse(self.ficha),
                FakeResponse(self.ficha),
            ]
        )

        jobs = self.scraper(http).scrape(limit=10)

        self.assertEqual(
            ["900102", "900101"], [job.url.rsplit("=", 1)[1] for job in jobs]
        )

    def test_without_queries_makes_no_requests(self):
        http = FakeHttp([FakeResponse(self.dataset)])

        self.assertEqual([], EmpleosPublicosScraper(http=http, today=TODAY).scrape())
        self.assertEqual([], http.calls)

    def test_query_argument_overrides_the_configured_queries(self):
        http = FakeHttp([FakeResponse(self.dataset), FakeResponse(self.ficha)])

        jobs = self.scraper(http).scrape(query="enfermeria", limit=10)

        self.assertEqual(1, len(jobs))
        self.assertIn("Enfermería", jobs[0].title)

    def test_region_comes_from_config(self):
        http = FakeHttp([FakeResponse(self.dataset), FakeResponse(self.ficha)])

        jobs = self.scraper(
            http, region="Región Metropolitana de Santiago"
        ).scrape(limit=10)

        self.assertEqual(1, len(jobs))
        self.assertEqual("900003", jobs[0].url.rsplit("=", 1)[1])

    def test_reports_a_changed_dataset(self):
        http = FakeHttp([FakeResponse("Cargo,Región del Cargo\nA,B\n")])

        with self.assertRaises(RuntimeError) as context:
            self.scraper(http).scrape()

        self.assertIn("cambió de columnas", str(context.exception))

    def test_reports_a_failed_download(self):
        http = FakeHttp([RuntimeError("HTTP 403")])

        with self.assertRaises(RuntimeError) as context:
            self.scraper(http).scrape()

        self.assertIn("HTTP 403", str(context.exception))

    def test_treats_an_empty_match_as_success(self):
        http = FakeHttp([FakeResponse(self.dataset)])

        self.assertEqual([], self.scraper(http, queries=["matron"]).scrape())

    def test_reads_a_dataset_served_with_a_bom(self):
        http = FakeHttp([FakeResponse("\ufeff" + self.dataset), FakeResponse(self.ficha)])

        jobs = self.scraper(http).scrape(limit=1)

        self.assertEqual(1, len(jobs))


class RunConfigTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp_dir.name)

    def tearDown(self):
        self.temp_dir.cleanup()

    def _write(self, data: dict) -> Path:
        path = self.dir / "config.yaml"
        path.write_text(yaml.dump(data, allow_unicode=True), encoding="utf-8")
        return path

    def test_the_source_is_opt_in_and_ordered_after_computrabajo(self):
        self.assertIn("empleos_publicos", SOURCE_ORDER)
        self.assertIn("empleos_publicos", OPT_IN_SOURCES)
        self.assertNotIn("empleos_publicos", DEFAULT_ENABLED)
        self.assertLess(
            SOURCE_ORDER.index("computrabajo"), SOURCE_ORDER.index("empleos_publicos")
        )
        self.assertLess(
            SOURCE_ORDER.index("empleos_publicos"), SOURCE_ORDER.index("ats")
        )

    def test_rejects_the_source_without_queries(self):
        path = self._write(
            {"sources": {"enabled": ["empleos_publicos"], "empleos_publicos": {"queries": []}}}
        )

        with self.assertRaises(ValueError):
            load_config(path)

    def test_requires_a_text_region(self):
        path = self._write(
            {
                "sources": {
                    "enabled": ["empleos_publicos"],
                    "empleos_publicos": {"queries": ["tecnologo"], "region": 5},
                }
            }
        )

        with self.assertRaises(ValueError):
            load_config(path)

    def test_accepts_queries_and_a_text_region(self):
        path = self._write(
            {
                "sources": {
                    "enabled": ["empleos_publicos"],
                    "empleos_publicos": {
                        "queries": ["tecnologo"],
                        "region": "Región de Valparaíso",
                    },
                }
            }
        )

        config = load_config(path)

        self.assertEqual(
            ["tecnologo"], config["sources"]["empleos_publicos"]["queries"]
        )
        self.assertEqual(
            "Región de Valparaíso", config["sources"]["empleos_publicos"]["region"]
        )

    def test_the_factory_is_registered(self):
        from job_harbor.main import SOURCE_FACTORIES

        self.assertIs(EmpleosPublicosScraper, SOURCE_FACTORIES["empleos_publicos"])


if __name__ == "__main__":
    unittest.main()
