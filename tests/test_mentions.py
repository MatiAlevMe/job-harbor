"""Tests for the per-profile mention policy."""

import unittest

from job_harbor.matcher.keyword import KeywordMatcher
from job_harbor.matcher.mentions import assess_mention
from job_harbor.model import Job, Profile

POLICY = {
    "required_any": [
        "morfofisiopatología",
        "citodiagnóstico",
        "citología",
        "citopatología",
        "histotecnología",
        "histotécnicas",
    ],
    "deferred_any": [
        "imagenología",
        "física médica",
        "oftalmología",
        "bioanálisis",
        "medicina nuclear",
        "radioterapia",
        "audiología",
    ],
    "default": "defer",
}


def make_profile(policy=POLICY) -> Profile:
    return Profile(
        name="Perfil Prueba",
        skills=["Citología"],
        cv_skills=["Citología"],
        skill_vocabulary=["Citología", "Imagenología"],
        mention_policy=policy,
    )


def make_job(title: str, description: str = "") -> Job:
    return Job(
        title=title,
        company="Laboratorio",
        location="Viña del Mar",
        description=description or title,
    )


class MentionPolicyTest(unittest.TestCase):
    def test_required_mention_is_accepted(self):
        result = assess_mention(
            make_job("Tecnólogo médico en citología"), make_profile()
        )

        self.assertFalse(result.deferred)

    def test_deferred_mention_is_marked(self):
        result = assess_mention(
            make_job("Tecnólogo médico - Imagenología y Física Médica"),
            make_profile(),
        )

        self.assertTrue(result.deferred)
        self.assertIn("imagenología", result.reason.lower())

    def test_required_wins_over_deferred(self):
        result = assess_mention(
            make_job(
                "Tecnólogo médico",
                "Se requiere mención en citología. Deseable experiencia en imagenología.",
            ),
            make_profile(),
        )

        self.assertFalse(result.deferred)

    def test_no_mention_uses_the_default(self):
        defer = assess_mention(make_job("Tecnólogo médico"), make_profile())
        include = assess_mention(
            make_job("Tecnólogo médico"),
            make_profile(dict(POLICY, default="include")),
        )

        self.assertTrue(defer.deferred)
        self.assertFalse(include.deferred)

    def test_accents_are_ignored(self):
        result = assess_mention(
            make_job("Tecnologo medico en morfofisiopatologia y citodiagnostico"),
            make_profile(),
        )

        self.assertFalse(result.deferred)

    def test_profile_without_policy_is_unaffected(self):
        result = assess_mention(make_job("Tecnólogo médico"), make_profile({}))

        self.assertFalse(result.deferred)

    def test_matcher_marks_deferred_offers_ineligible(self):
        breakdown = KeywordMatcher(make_profile()).evaluate(
            make_job("Tecnólogo médico - Oftalmología")
        )

        self.assertFalse(breakdown.eligible)
        self.assertEqual(0, breakdown.score)
        self.assertIn("Mención diferida", breakdown.reason)


if __name__ == "__main__":
    unittest.main()
