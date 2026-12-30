"""Tests for the declarative YAML profile and its skill vocabulary."""

import os
import tempfile
import unittest
from pathlib import Path

import yaml

from job_harbor.matcher.keyword import KeywordMatcher
from job_harbor.matcher.skills import assess_skills
from job_harbor.model import Job
from job_harbor.profile.loader import PROFILE_PATH_ENV, load_profile

PROFILE = {
    "name": "Fernanda Ejemplo",
    "title": "Tecnóloga Médica",
    "education": "Tecnología Médica — Universidad Ejemplo",
    "experience_years": 1.5,
    "languages": ["Spanish", "English B2"],
    "skills": ["Citología", "Histotecnología", "Atención al cliente"],
    "skill_vocabulary": [
        "Citología",
        "Histotecnología",
        "Atención al cliente",
        "Inmunofluorescencia",
    ],
    "locations": ["Viña del Mar", "Valparaíso"],
    "evidence": ["Citología: 250 a 450 láminas diarias"],
}


class YamlProfileTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp_dir.name)
        self.previous_env = {
            key: os.environ.pop(key, None)
            for key in (
                PROFILE_PATH_ENV,
                "GUIA_LABORAL_PATH",
                "JOB_HARBOR_REQUIRE_PROFILE",
                "JOB_HARBOR_EXPERIENCE_YEARS",
            )
        }
        os.environ["JOB_HARBOR_REQUIRE_PROFILE"] = "1"

    def tearDown(self):
        for key, value in self.previous_env.items():
            os.environ.pop(key, None)
            if value is not None:
                os.environ[key] = value
        self.temp_dir.cleanup()

    def _write_profile(self, data: dict) -> Path:
        path = self.dir / "profile.yaml"
        path.write_text(yaml.dump(data, allow_unicode=True), encoding="utf-8")
        return path

    def test_loads_declarative_fields(self):
        os.environ[PROFILE_PATH_ENV] = str(self._write_profile(PROFILE))

        profile = load_profile()

        self.assertEqual("Fernanda Ejemplo", profile.name)
        self.assertEqual("Tecnóloga Médica", profile.title)
        self.assertEqual("Tecnología Médica — Universidad Ejemplo", profile.education)
        self.assertEqual(1.5, profile.experience_years)
        self.assertEqual("junior", profile.seniority_level)
        self.assertEqual(PROFILE["skills"], profile.skills)
        self.assertEqual(PROFILE["skills"], profile.cv_skills)
        self.assertEqual(PROFILE["skill_vocabulary"], profile.skill_vocabulary)
        self.assertEqual(["Viña del Mar", "Valparaíso"], profile.locations)
        self.assertEqual(["Spanish", "English B2"], profile.languages)
        self.assertEqual(64, len(profile.profile_hash))
        self.assertIn("Habilidades: Citología", profile.raw_text)

    def test_profile_file_can_live_in_a_directory(self):
        self._write_profile(PROFILE)
        os.environ[PROFILE_PATH_ENV] = str(self.dir)

        profile = load_profile()

        self.assertEqual("Fernanda Ejemplo", profile.name)

    def test_missing_optional_fields_use_safe_defaults(self):
        path = self._write_profile(
            {"name": "Perfil Mínimo", "skills": ["Citología", "Histotecnología"]}
        )
        os.environ[PROFILE_PATH_ENV] = str(path)

        profile = load_profile()

        self.assertEqual("", profile.title)
        self.assertEqual(["Citología", "Histotecnología"], profile.skill_vocabulary)
        self.assertEqual(
            ["Viña del Mar", "Valparaíso", "Reñaca", "Santiago", "Remoto Chile", "Remoto Mundial"],
            profile.locations,
        )

    def test_missing_name_or_skills_fails(self):
        for data in ({"skills": ["Citología"]}, {"name": "Sin skills"}):
            path = self._write_profile(data)
            os.environ[PROFILE_PATH_ENV] = str(path)
            with self.assertRaises(ValueError):
                load_profile()

    def test_wrong_shape_fails(self):
        path = self.dir / "profile.yaml"
        path.write_text("- solo\n- una\n- lista\n", encoding="utf-8")
        os.environ[PROFILE_PATH_ENV] = str(path)

        with self.assertRaises(ValueError):
            load_profile()

    def test_empty_skill_score_is_loaded_and_used(self):
        os.environ[PROFILE_PATH_ENV] = str(
            self._write_profile(dict(PROFILE, empty_skill_score=20))
        )
        profile = load_profile()
        job = Job(
            title="Garzón",
            company="Restaurante",
            location="Viña del Mar",
            description="Atención de mesas y limpieza del salón.",
        )

        assessment = assess_skills(job, profile)

        self.assertEqual(20.0, profile.empty_skill_score)
        self.assertEqual(20.0, assessment.technical_score)

    def test_require_skill_match_marks_unrelated_jobs_ineligible(self):
        os.environ[PROFILE_PATH_ENV] = str(
            self._write_profile(dict(PROFILE, require_skill_match=True))
        )
        profile = load_profile()

        unrelated = KeywordMatcher(profile).evaluate(
            Job(
                title="Garzón",
                company="Restaurante",
                location="Viña del Mar",
                description="Atención de mesas y limpieza del salón.",
            )
        )
        self.assertFalse(unrelated.eligible)
        self.assertEqual(0, unrelated.score)
        self.assertIn("Sin skills", unrelated.reason)

        related = KeywordMatcher(profile).evaluate(
            Job(
                title="Tecnóloga médica",
                company="Laboratorio",
                location="Viña del Mar",
                description="Buscamos tecnóloga médica con experiencia en citología.",
            )
        )
        self.assertTrue(related.eligible)

    def test_invalid_require_skill_match_fails(self):
        os.environ[PROFILE_PATH_ENV] = str(
            self._write_profile(dict(PROFILE, require_skill_match="yes"))
        )

        with self.assertRaises(ValueError):
            load_profile()

    def test_invalid_empty_skill_score_fails(self):
        os.environ[PROFILE_PATH_ENV] = str(
            self._write_profile(dict(PROFILE, empty_skill_score=120))
        )

        with self.assertRaises(ValueError):
            load_profile()

    def test_mention_policy_is_loaded_and_validated(self):
        data = dict(
            PROFILE,
            mention_policy={
                "required_any": ["citología"],
                "deferred_any": ["imagenología"],
                "default": "defer",
            },
        )
        os.environ[PROFILE_PATH_ENV] = str(self._write_profile(data))

        profile = load_profile()

        self.assertEqual(data["mention_policy"], profile.mention_policy)

        bad = self._write_profile(
            dict(PROFILE, mention_policy={"default": "maybe"})
        )
        os.environ[PROFILE_PATH_ENV] = str(bad)
        with self.assertRaises(ValueError):
            load_profile()

    def test_location_policy_is_loaded_and_validated(self):
        data = dict(
            PROFILE,
            location_policy={
                "onsite_areas": [{"names": ["Reñaca"], "score": 100}],
                "santiago": {"min_score": 85, "score": 40},
                "remote": 80,
            },
        )
        os.environ[PROFILE_PATH_ENV] = str(self._write_profile(data))

        profile = load_profile()

        self.assertEqual(data["location_policy"], profile.location_policy)

        bad = self._write_profile(
            {"name": "Perfil", "skills": ["Citología"], "location_policy": []}
        )
        os.environ[PROFILE_PATH_ENV] = str(bad)
        with self.assertRaises(ValueError):
            load_profile()

    def test_declared_vocabulary_is_used_by_the_matcher(self):
        os.environ[PROFILE_PATH_ENV] = str(self._write_profile(PROFILE))
        profile = load_profile()
        job = Job(
            title="Tecnóloga médica",
            company="Laboratorio",
            location="Viña del Mar",
            description="Buscamos tecnóloga médica con experiencia en citología.",
        )

        assessment = assess_skills(job, profile)

        self.assertIn("Citología", assessment.found)
        self.assertGreater(assessment.technical_score, 0)
        self.assertNotIn("Python", assessment.gap)

    def test_profile_without_vocabulary_uses_the_tech_default(self):
        from job_harbor.model import Profile

        profile = Profile(
            name="Perfil Tech",
            skills=["Python"],
            cv_skills=["Python"],
        )
        job = Job(
            title="Backend Engineer",
            company="Empresa",
            location="Remote",
            description="Buscamos Python y SQL.",
        )

        assessment = assess_skills(job, profile)

        self.assertIn("Python", assessment.found)


if __name__ == "__main__":
    unittest.main()
