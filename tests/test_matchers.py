import unittest

from job_harbor.matcher.keyword import KeywordMatcher
from job_harbor.matcher.llm import RUBRIC_VERSION, LLMMatcher
from job_harbor.model import Job, Profile


class MatcherRolelessTest(unittest.TestCase):
    def setUp(self):
        self.profile = Profile(
            name="Candidato",
            title="Ingeniero Civil Informático",
            skills=["Python", "SQL", "Docker"],
            experience_years=1.5,
            seniority_level="junior",
            education="Ingeniero Civil Informático",
            locations=["Remoto Chile", "Valparaíso"],
            raw_text="Resumen profesional con Python y SQL.",
        )
        self.job = Job(
            title="Backend Engineer",
            company="Empresa",
            location="Remote Chile",
            remote=True,
            description="Buscamos Python y SQL. Docker es un plus.",
        )

    def test_keyword_matcher_does_not_award_role_bonus(self):
        score, reason, skills_found, _ = KeywordMatcher(self.profile).match(self.job)

        self.assertGreater(score, 0)
        self.assertNotIn("Rol coincide", reason)
        self.assertIn("Python", skills_found)

    def test_keyword_matcher_handles_unknown_experience(self):
        self.profile.experience_years = 0
        score, reason, _, _ = KeywordMatcher(self.profile).match(self.job)

        self.assertGreaterEqual(score, 0)
        self.assertNotIn("Rol coincide", reason)

    def test_llm_prompt_has_no_role_preferences(self):
        prompt = LLMMatcher(self.profile)._build_prompt(self.job)

        self.assertNotIn("Roles preferidos", prompt)
        self.assertIn("No existe una lista de roles preferidos", prompt)
        self.assertNotIn("Si la oferta es \"Full Stack Engineer\"", prompt)
        self.assertIn("ratio", prompt)
        self.assertIn("tope 55", prompt)
        self.assertIn("No dupliques penalizaciones", prompt)

    def test_rubric_version_was_bumped_for_v3(self):
        self.assertEqual(RUBRIC_VERSION, "roleless-v3")


if __name__ == "__main__":
    unittest.main()
