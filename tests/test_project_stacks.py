import os
import tempfile
import unittest
from pathlib import Path

from job_harbor.profile.loader import load_profile

CV_TEXT = """# Persona Ejemplo

*_Ingeniero Civil Informático | Desarrollo de Software_*

- *City*: Viña del Mar, Chile

## Proyectos

### KineViz
"""

RESUME_TEXT = """== Habilidades

*Desarrollo:* Python, SQL. +
"""

STACKS_TEXT = """# Stacks Tecnológicos y Proyectos

## Índice

1. KineViz
2. FireGuard

## KineViz

Aplicación de escritorio para análisis biomecánico.

### Stack

| Capa | Tecnología |
|------|------------|
| **Backend** | Python, scipy |
| **GUI** | Tkinter |

## FireGuard

Plataforma PWA de alerta temprana.

### Stack

| Capa | Tecnología |
|------|------------|
| **Frontend** | JavaScript, Vite |

## Resumen Visual

| Proyecto | Backend |
|----------|---------|
| **KineViz** | Ruby |
"""


class ProjectStacksLoaderTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.repo = Path(self.temp_dir.name)
        (self.repo / "cv").mkdir()
        (self.repo / "resume").mkdir()
        (self.repo / "docs").mkdir()
        (self.repo / "cv" / "cv-es.adoc").write_text(CV_TEXT, encoding="utf-8")
        (self.repo / "resume" / "resume-es.adoc").write_text(
            RESUME_TEXT, encoding="utf-8-sig"
        )
        self.stacks_path = self.repo / "docs" / "project-stacks.md"
        self.stacks_path.write_text(STACKS_TEXT, encoding="utf-8")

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

    def test_parses_project_tables_into_stacks(self):
        profile = load_profile()

        self.assertEqual(
            set(profile.project_stacks),
            {"KineViz", "FireGuard"},
        )
        self.assertEqual(
            profile.project_stacks["KineViz"],
            ["Python", "Tkinter", "scipy"],
        )
        self.assertEqual(
            profile.project_stacks["FireGuard"],
            ["JavaScript", "Vite"],
        )

    def test_ignored_sections_do_not_become_projects(self):
        profile = load_profile()

        self.assertNotIn("Índice", profile.project_stacks)
        self.assertNotIn("Resumen Visual", profile.project_stacks)
        self.assertNotIn("Ruby", profile.skills)

    def test_stacks_extend_skills_and_evidence(self):
        profile = load_profile()

        self.assertIn("scipy", profile.skills)
        self.assertIn("Vite", profile.skills)
        self.assertIn("Python", profile.skills)
        self.assertEqual(profile.skills, sorted(profile.skills))
        self.assertIn("Python", profile.cv_skills)
        self.assertNotIn("scipy", profile.cv_skills)
        self.assertNotIn("Vite", profile.cv_skills)
        self.assertEqual(profile.cv_skills, sorted(profile.cv_skills))
        self.assertEqual(len(profile.evidence), 2)
        self.assertTrue(any(item.startswith("KineViz:") for item in profile.evidence))
        self.assertTrue(any(item.startswith("FireGuard:") for item in profile.evidence))

    def test_profile_hash_is_stable_and_tracks_sources(self):
        first = load_profile()
        second = load_profile()

        self.assertEqual(len(first.profile_hash), 64)
        self.assertEqual(first.profile_hash, second.profile_hash)

        self.stacks_path.write_text(
            STACKS_TEXT.replace("Tkinter", "Qt"),
            encoding="utf-8",
        )
        changed = load_profile()

        self.assertNotEqual(first.profile_hash, changed.profile_hash)

    def test_missing_project_stacks_file_is_not_fatal(self):
        self.stacks_path.unlink()

        profile = load_profile()

        self.assertEqual(profile.project_stacks, {})
        self.assertEqual(profile.evidence, [])
        self.assertTrue(profile.skills)
        self.assertEqual(len(profile.profile_hash), 64)

    def test_unparseable_project_stacks_file_is_not_fatal(self):
        self.stacks_path.write_text("# Sin tablas\n\nTexto libre.\n", encoding="utf-8")

        profile = load_profile()

        self.assertEqual(profile.project_stacks, {})
        self.assertEqual(profile.evidence, [])
        self.assertIn("Python", profile.skills)


if __name__ == "__main__":
    unittest.main()
