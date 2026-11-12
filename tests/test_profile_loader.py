import os
import tempfile
import unittest
from pathlib import Path

from job_harbor.profile.loader import load_profile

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

### Proyecto Dos

- **Stack**: SQL
"""

RESUME_TEXT = """*_Ingeniero Civil Informático | QA Automation, Desarrollo de Software e IA Aplicada_*

== Habilidades

*Desarrollo:* Python, TypeScript, SQL. +
*Datos e IA:* RAG, NL2SQL, Gemini API. +
"""


class ProfileLoaderTest(unittest.TestCase):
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

    def test_profile_uses_sources_and_has_no_role_fields(self):
        profile = load_profile()

        self.assertEqual(profile.name, "Matías Ejemplo")
        self.assertEqual(
            profile.title,
            "Ingeniero Civil Informático | QA Automation, Desarrollo de Software e IA Aplicada",
        )
        self.assertFalse(hasattr(profile, "preferred_roles"))
        self.assertFalse(hasattr(profile, "resume_variants"))
        self.assertEqual(profile.projects, ["Proyecto Uno", "Proyecto Dos"])
        self.assertIn("Viña del Mar", profile.locations)

    def test_resume_bom_and_skills_are_clean(self):
        profile = load_profile()

        self.assertFalse(profile.raw_text.startswith("\ufeff"))
        self.assertEqual(profile.skills, sorted(profile.skills))
        self.assertIn("Python", profile.skills)
        self.assertIn("Ruby on Rails", profile.skills)
        self.assertIn("RAG", profile.skills)
        self.assertIn("NL2SQL", profile.skills)
        self.assertIn("Gemini API", profile.skills)
        self.assertNotIn("C", profile.skills)
        self.assertNotIn("R", profile.skills)

    def test_experience_is_explicit(self):
        profile = load_profile()
        self.assertEqual(profile.experience_years, 1.5)
        self.assertEqual(profile.seniority_level, "junior")

    def test_required_profile_fails_when_sources_are_missing(self):
        os.environ["GUIA_LABORAL_PATH"] = str(self.repo / "missing")

        with self.assertRaises(FileNotFoundError):
            load_profile()

    def test_non_required_profile_returns_fallback(self):
        os.environ["GUIA_LABORAL_PATH"] = str(self.repo / "missing")

        profile = load_profile(required=False)

        self.assertEqual(profile.name, "Candidato")
        self.assertFalse(hasattr(profile, "preferred_roles"))


if __name__ == "__main__":
    unittest.main()
