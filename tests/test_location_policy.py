"""Tests for the per-profile location policy and its Santiago score gate."""

import unittest

from job_harbor.matcher.eligibility import assess_eligibility
from job_harbor.matcher.keyword import KeywordMatcher
from job_harbor.model import Job, Profile

TM_POLICY = {
    "onsite_areas": [
        {"names": ["Reñaca"], "score": 100},
        {"names": ["Viña del Mar"], "score": 96},
        {"names": ["Concón"], "score": 92},
        {"names": ["Valparaíso"], "score": 88},
        {"names": ["Quilpué", "Villa Alemana"], "score": 78},
    ],
    "other_chile": False,
    "santiago": {"min_score": 85, "score": 40},
    "remote": 80,
}

SALES_POLICY = {
    "onsite_areas": [
        {"names": ["Reñaca"], "score": 100},
        {"names": ["Viña del Mar"], "score": 96},
        {"names": ["Concón"], "score": 92},
        {"names": ["Valparaíso"], "score": 88},
        {"names": ["Quilpué", "Villa Alemana"], "score": 78},
    ],
    "other_chile": False,
    "remote": False,
}


def make_profile(policy: dict) -> Profile:
    return Profile(
        name="Perfil Prueba",
        skills=["Citología"],
        cv_skills=["Citología"],
        skill_vocabulary=["Citología"],
        location_policy=policy,
    )


def make_job(location: str, remote: bool = False, title: str = "Tecnóloga médica") -> Job:
    return Job(
        title=title,
        company="Laboratorio",
        location=location,
        remote=remote,
        description="Buscamos tecnóloga médica con experiencia en citología.",
    )


class AreaPriorityTest(unittest.TestCase):
    def setUp(self):
        self.profile = make_profile(TM_POLICY)

    def test_area_scores_follow_the_declared_priority(self):
        expected = {
            "Reñaca, Viña del Mar": 100,
            "Viña del Mar, Chile": 96,
            "Concón": 92,
            "Valparaíso": 88,
            "Quilpué": 78,
            "Villa Alemana": 78,
        }
        for location, score in expected.items():
            with self.subTest(location=location):
                result = assess_eligibility(make_job(location), self.profile)
                self.assertTrue(result.eligible)
                self.assertEqual(score, result.modality_score)

    def test_unaccented_locations_match(self):
        result = assess_eligibility(make_job("Vina del Mar"), self.profile)

        self.assertTrue(result.eligible)
        self.assertEqual(96, result.modality_score)

    def test_other_cities_are_rejected_when_other_chile_is_false(self):
        result = assess_eligibility(make_job("Rancagua, Chile"), self.profile)

        self.assertFalse(result.eligible)
        self.assertEqual(0, result.modality_score)

    def test_remote_uses_the_configured_score(self):
        result = assess_eligibility(make_job("Remoto Chile"), self.profile)

        self.assertTrue(result.eligible)
        self.assertEqual(80, result.modality_score)

    def test_profile_without_policy_keeps_previous_behavior(self):
        result = assess_eligibility(make_job("Santiago"), Profile())

        self.assertTrue(result.eligible)
        self.assertEqual(40, result.modality_score)
        self.assertIsNone(result.min_score_gate)


class SantiagoGateTest(unittest.TestCase):
    def test_santiago_returns_the_gate(self):
        result = assess_eligibility(make_job("Santiago"), make_profile(TM_POLICY))

        self.assertTrue(result.eligible)
        self.assertEqual(85, result.min_score_gate)
        self.assertIn("score ≥ 85", result.reason)

    def test_sales_profile_rejects_santiago_and_remote(self):
        sales = make_profile(SALES_POLICY)

        self.assertFalse(assess_eligibility(make_job("Santiago"), sales).eligible)
        self.assertFalse(
            assess_eligibility(make_job("Remoto Chile", remote=True), sales).eligible
        )

    def test_matcher_zeroes_a_santiago_job_below_the_gate(self):
        profile = make_profile(dict(TM_POLICY, santiago={"min_score": 100}))
        job = make_job("Santiago")

        breakdown = KeywordMatcher(profile).evaluate(job)

        self.assertFalse(breakdown.eligible)
        self.assertEqual(0, breakdown.score)
        self.assertIn("Santiago requiere score ≥ 100", breakdown.reason)

    def test_matcher_keeps_a_santiago_job_above_the_gate(self):
        profile = make_profile(dict(TM_POLICY, santiago={"min_score": 1}))
        job = make_job("Santiago")

        breakdown = KeywordMatcher(profile).evaluate(job)

        self.assertTrue(breakdown.eligible)
        self.assertGreater(breakdown.score, 0)


if __name__ == "__main__":
    unittest.main()
