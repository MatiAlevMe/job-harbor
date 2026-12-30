"""Contract tests for the baseline behavior of ``job-harbor-priv``.

The engine is about to gain configuration for queries, filters and profiles.
These tests freeze what the private runner depends on today so a silent change
cannot alter Mati's daily results.

If a behavior changes on purpose, update the test and the corresponding
``run.yaml`` in the private runner in the same change.
"""

import os
import tempfile
import unittest
from pathlib import Path

from bs4 import BeautifulSoup

from job_harbor.matcher.keyword import KeywordMatcher
from job_harbor.profile.loader import (
    DEFAULT_EXPERIENCE_YEARS,
    DEFAULT_LOCATIONS,
    load_profile,
)
from job_harbor.scrapers.jooble import NON_TECH_TITLE_WORDS, SEARCH_QUERIES
from job_harbor.scrapers.linkedin import QUERIES, TECH_KEYWORDS

LINKEDIN_CARD = """
<li>
  <h3 class="base-search-card__title">{title}</h3>
  <h4 class="base-search-card__subtitle"><a href="#">Empresa</a></h4>
  <span class="job-search-card__location">Viña del Mar, Chile</span>
  <a class="base-card__full-link" href="https://www.linkedin.com/jobs/view/1">Ver</a>
</li>
"""

JOOBLE_ENTRY = {
    "title": "Backend Engineer",
    "company": "Empresa",
    "link": "https://cl.jooble.org/jdp/1",
    "location": "Viña del Mar",
    "snippet": "Python y SQL",
}


def _linkedin_card(title: str):
    return BeautifulSoup(LINKEDIN_CARD.format(title=title), "html.parser").li


class ScraperContractTest(unittest.TestCase):
    def test_linkedin_default_queries_are_frozen(self):
        self.assertEqual(
            QUERIES,
            [
                ("developer", "Chile"),
                ("engineer", "Chile"),
                ("qa automation", "Chile"),
                ("backend", "Chile"),
                ("full stack", "Chile"),
                ("developer", "Remote"),
                ("engineer", "Remote"),
                ("qa automation", "Remote"),
            ],
        )

    def test_linkedin_tech_keywords_are_frozen(self):
        self.assertEqual(
            TECH_KEYWORDS,
            [
                "engineer", "developer", "programmer", "software",
                "full stack", "fullstack", "backend", "back-end",
                "frontend", "front-end", "devops", "data", "qa", "test",
                "automation", "python", "java", "javascript", "ruby", "rails",
                "react", "node", "cloud", "ml", "ai", "machine learning", "sdet",
            ],
        )

    def test_linkedin_rejects_titles_outside_tech_vocabulary(self):
        from job_harbor.scrapers.linkedin import LinkedInScraper

        scraper = LinkedInScraper()
        self.assertIsNone(scraper._parse_card(_linkedin_card("Tecnólogo Médico")))
        self.assertIsNone(scraper._parse_card(_linkedin_card("Vendedora Part Time")))

    def test_linkedin_accepts_tech_titles(self):
        from job_harbor.scrapers.linkedin import LinkedInScraper

        job = LinkedInScraper()._parse_card(_linkedin_card("Backend Engineer"))
        self.assertIsNotNone(job)
        self.assertEqual(job.source, "linkedin")

    def test_jooble_default_queries_are_frozen(self):
        self.assertEqual(
            SEARCH_QUERIES,
            [
                "full stack developer",
                "QA automation engineer",
                "backend engineer",
                "software engineer",
                "Python developer",
                "Ruby on Rails developer",
                "data scientist",
                "devops engineer",
                "frontend developer",
            ],
        )

    def test_jooble_excluded_title_words_are_frozen(self):
        self.assertEqual(
            NON_TECH_TITLE_WORDS,
            [
                "writer", "writing", "content", "copywriter", "editor",
                "sales", "marketing", "hr", "recruiter",
                "customer support", "medical", "nurse", "teacher",
                "accountant", "finance", "legal", "driver", "delivery",
            ],
        )

    def test_jooble_rejects_excluded_english_titles(self):
        from job_harbor.scrapers.jooble import JoobleScraper

        scraper = JoobleScraper()
        for title in (
            "Sales Assistant",
            "Registered Nurse",
            "Customer Support Specialist",
            "Marketing Manager",
        ):
            entry = dict(JOOBLE_ENTRY, title=title)
            self.assertIsNone(scraper._parse_job(entry), title)

    def test_jooble_accepts_tech_titles(self):
        from job_harbor.scrapers.jooble import JoobleScraper

        job = JoobleScraper()._parse_job(JOOBLE_ENTRY)
        self.assertIsNotNone(job)
        self.assertEqual(job.source, "jooble")

    def test_jooble_does_not_filter_spanish_medical_titles(self):
        # The exclusion list is English-only: Spanish titles survive the scraper
        # and are dropped later by queries and scoring. Recorded as baseline.
        from job_harbor.scrapers.jooble import JoobleScraper

        entry = dict(JOOBLE_ENTRY, title="Tecnólogo Médico")
        job = JoobleScraper()._parse_job(entry)
        self.assertIsNotNone(job)

    def test_scrapers_keep_defaults_without_config(self):
        from job_harbor.scrapers.jooble import JoobleScraper
        from job_harbor.scrapers.linkedin import LinkedInScraper

        linkedin = LinkedInScraper()
        jooble = JoobleScraper()

        self.assertEqual(QUERIES, linkedin.queries)
        self.assertEqual(TECH_KEYWORDS, linkedin.title_keywords)
        self.assertEqual(SEARCH_QUERIES, jooble.queries)
        self.assertEqual(NON_TECH_TITLE_WORDS, jooble.exclude_title_words)

    def test_linkedin_accepts_config_overrides(self):
        from job_harbor.scrapers.linkedin import LinkedInScraper

        scraper = LinkedInScraper(title_keywords=["tecnólogo"])

        self.assertIsNotNone(scraper._parse_card(_linkedin_card("Tecnólogo Médico")))
        self.assertIsNone(scraper._parse_card(_linkedin_card("Backend Engineer")))

    def test_jooble_accepts_config_overrides(self):
        from job_harbor.scrapers.jooble import JoobleScraper

        scraper = JoobleScraper(queries=["vendedora"], exclude_title_words=[])

        entry = dict(JOOBLE_ENTRY, title="Sales Assistant")
        self.assertIsNotNone(scraper._parse_job(entry))
        self.assertEqual(["vendedora"], scraper.queries)

    def test_chilean_sources_stay_opt_in(self):
        from job_harbor.run_config import DEFAULT_ENABLED, SOURCE_ORDER

        for name in ("bne", "computrabajo"):
            self.assertIn(name, SOURCE_ORDER)
            self.assertNotIn(name, DEFAULT_ENABLED)

    def test_source_factories_cover_the_chilean_sources(self):
        from job_harbor.main import SOURCE_FACTORIES
        from job_harbor.scrapers.bne import BNEScraper
        from job_harbor.scrapers.computrabajo import ComputrabajoScraper

        self.assertIs(BNEScraper, SOURCE_FACTORIES["bne"])
        self.assertIs(ComputrabajoScraper, SOURCE_FACTORIES["computrabajo"])


class MatcherContractTest(unittest.TestCase):
    def test_keyword_weights_are_frozen(self):
        self.assertEqual(
            KeywordMatcher.WEIGHTS,
            {
                "technical": 0.40,
                "seniority": 0.20,
                "modality": 0.20,
                "compensation": 0.10,
                "recency": 0.10,
            },
        )


CV_TEXT = """# Matías Ejemplo

*_Ingeniero Civil Informático | QA Automation, Desarrollo de Software e IA Aplicada_*

- *City*: Viña del Mar, Chile

## Experiencia

### Empresa Ejemplo

#### Software Engineer (Enero 2024 - Diciembre 2024)

_Stack_: Python, SQL, Docker, Ruby on Rails.

## Proyectos

### Proyecto Uno

- **Stack**: Python
"""

RESUME_TEXT = """*_Ingeniero Civil Informático | QA Automation, Desarrollo de Software e IA Aplicada_*

== Habilidades

*Desarrollo:* Python, TypeScript, SQL. +
*Datos e IA:* RAG, NL2SQL, Gemini API. +
"""


class ProfileContractTest(unittest.TestCase):
    """Freeze the loader output for the profile shape Mati maintains today."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.repo = Path(self.temp_dir.name)
        (self.repo / "cv").mkdir()
        (self.repo / "resume").mkdir()
        (self.repo / "cv" / "cv-es.adoc").write_text(CV_TEXT, encoding="utf-8")
        (self.repo / "resume" / "resume-es.adoc").write_text(
            RESUME_TEXT, encoding="utf-8-sig"
        )
        self.previous_env = {
            "GUIA_LABORAL_PATH": os.environ.get("GUIA_LABORAL_PATH"),
            "JOB_HARBOR_REQUIRE_PROFILE": os.environ.get("JOB_HARBOR_REQUIRE_PROFILE"),
            "JOB_HARBOR_EXPERIENCE_YEARS": os.environ.get("JOB_HARBOR_EXPERIENCE_YEARS"),
        }
        os.environ["GUIA_LABORAL_PATH"] = str(self.repo)
        os.environ["JOB_HARBOR_REQUIRE_PROFILE"] = "1"
        os.environ["JOB_HARBOR_EXPERIENCE_YEARS"] = "1.5"

    def tearDown(self):
        for key, value in self.previous_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.temp_dir.cleanup()

    def test_profile_fields_are_frozen(self):
        profile = load_profile()

        self.assertEqual("Matías Ejemplo", profile.name)
        self.assertEqual(
            "Ingeniero Civil Informático | QA Automation, Desarrollo de Software e IA Aplicada",
            profile.title,
        )
        self.assertEqual("Ingeniero Civil Informático — PUCV", profile.education)
        self.assertEqual(["Spanish", "English C2"], profile.languages)
        self.assertEqual(1.5, profile.experience_years)

    def test_profile_skills_are_frozen(self):
        profile = load_profile()

        self.assertEqual(
            [
                "Docker",
                "Gemini API",
                "NL2SQL",
                "Python",
                "RAG",
                "Ruby on Rails",
                "SQL",
                "TypeScript",
            ],
            profile.skills,
        )

    def test_profile_defaults_are_frozen(self):
        self.assertEqual(1.5, DEFAULT_EXPERIENCE_YEARS)
        self.assertEqual(
            [
                "Viña del Mar",
                "Valparaíso",
                "Reñaca",
                "Santiago",
                "Remoto Chile",
                "Remoto Mundial",
            ],
            DEFAULT_LOCATIONS,
        )


if __name__ == "__main__":
    unittest.main()
