import unittest

from job_harbor.main import _select_llm_candidates
from job_harbor.matcher.eligibility import assess_eligibility
from job_harbor.matcher.experience import apply_experience_cap
from job_harbor.matcher.keyword import KeywordMatcher
from job_harbor.matcher.skills import assess_skills
from job_harbor.model import Job, Profile


def _profile(**overrides):
    values = {
        "name": "Candidato",
        "title": "Ingeniero Civil Informático",
        "skills": ["Python", "SQL", "Ruby on Rails"],
        "experience_years": 1.5,
        "seniority_level": "junior",
    }
    values.update(overrides)
    return Profile(**values)


def _job(**overrides):
    values = {
        "title": "Backend Engineer",
        "company": "Acme",
        "location": "Remote - Worldwide",
        "remote": True,
        "requirements": ["Python", "SQL"],
    }
    values.update(overrides)
    return Job(**values)


class RealGapTest(unittest.TestCase):
    def test_gap_is_offer_skills_missing_from_profile(self):
        profile = _profile()
        job = _job(requirements=["Python", "Java", "AWS"])

        assessment = assess_skills(job, profile)

        self.assertEqual(assessment.gap, ["AWS", "Java"])
        self.assertIn("Python", assessment.found)
        self.assertNotIn("SQL", assessment.gap)
        self.assertNotIn("Ruby on Rails", assessment.gap)

    def test_profile_skills_absent_from_offer_are_not_gaps(self):
        profile = _profile()
        job = _job(requirements=["Python"])

        assessment = assess_skills(job, profile)

        self.assertEqual(assessment.gap, [])
        for skill in ("SQL", "Ruby on Rails"):
            self.assertNotIn(skill, assessment.gap)

    def test_project_evidence_fills_a_skill_and_shows_in_reason(self):
        profile = _profile(
            skills=["Python", "SQL"],
            project_stacks={"KineViz": ["Java"]},
        )
        job = _job(requirements=["Python", "Java"])

        assessment = assess_skills(job, profile)

        self.assertIn("Java", assessment.found)
        self.assertNotIn("Java", assessment.gap)
        self.assertEqual(assessment.evidence, ["KineViz (Java)"])

        breakdown = KeywordMatcher(profile).evaluate(job)

        self.assertIn("Evidencia: KineViz (Java)", breakdown.reason)
        self.assertGreater(breakdown.technical, 0)

    def test_project_only_skill_uses_evidence_weight(self):
        profile = _profile(
            skills=["Python", "Java"],
            cv_skills=["Python"],
            project_stacks={"KineViz": ["Java"]},
        )
        job = _job(requirements=["Python", "Java"])

        assessment = assess_skills(job, profile)

        self.assertIn("Java", assessment.found)
        self.assertNotIn("Java", assessment.gap)
        self.assertEqual(assessment.evidence, ["KineViz (Java)"])
        self.assertEqual(assessment.technical_score, 87.5)

    def test_no_explicit_requirements_uses_mentioned_technologies(self):
        profile = _profile(skills=["Python"])
        job = _job(
            requirements=[],
            description="Trabajarás con Python y Kafka en un equipo distribuido.",
        )

        assessment = assess_skills(job, profile)

        self.assertIn("Kafka", assessment.gap)
        self.assertIn("Python", assessment.found)


class EligibilityTest(unittest.TestCase):
    def _assess(self, location, remote):
        return assess_eligibility(
            Job(title="Engineer", company="Acme", location=location, remote=remote)
        )

    def test_remote_worldwide_is_eligible(self):
        result = self._assess("Remote - Worldwide", True)

        self.assertTrue(result.eligible)
        self.assertEqual(result.work_mode, "remote")
        self.assertEqual(result.remote_scope, "worldwide")
        self.assertEqual(result.modality_score, 100)

    def test_remote_latam_is_eligible(self):
        result = self._assess("Remote - LATAM", True)

        self.assertTrue(result.eligible)
        self.assertEqual(result.remote_scope, "latam")
        self.assertEqual(result.modality_score, 95)

    def test_remote_restricted_to_another_country_is_ineligible(self):
        result = self._assess("Remote - Poland", True)

        self.assertFalse(result.eligible)
        self.assertEqual(result.remote_scope, "country:poland")
        self.assertEqual(result.modality_score, 0)

    def test_onsite_santiago_is_eligible(self):
        result = self._assess("Santiago, Chile", False)

        self.assertTrue(result.eligible)
        self.assertEqual(result.work_mode, "onsite")
        self.assertEqual(result.remote_scope, "chile")
        self.assertEqual(result.modality_score, 40)
        self.assertIn("Santiago", result.reason)

    def test_hybrid_valparaiso_is_eligible(self):
        result = self._assess("Híbrido - Viña del Mar", False)

        self.assertTrue(result.eligible)
        self.assertEqual(result.work_mode, "hybrid")
        self.assertEqual(result.modality_score, 85)

    def test_onsite_outside_chile_is_ineligible(self):
        result = self._assess("Berlin, Germany", False)

        self.assertFalse(result.eligible)
        self.assertEqual(result.modality_score, 0)

    def test_unknown_location_is_eligible_for_review(self):
        result = self._assess("", False)

        self.assertTrue(result.eligible)
        self.assertEqual(result.work_mode, "unknown")
        self.assertEqual(result.remote_scope, "unknown")
        self.assertEqual(result.modality_score, 50)


class CompositeScoreTest(unittest.TestCase):
    def test_composite_uses_documented_weights(self):
        profile = _profile(skills=["Python", "SQL"])
        job = _job(
            requirements=["Python", "SQL"],
            salary_range=None,
            posted_date=None,
        )

        breakdown = KeywordMatcher(profile).evaluate(job)

        self.assertEqual(breakdown.technical, 100.0)
        self.assertEqual(breakdown.seniority, 100.0)
        self.assertEqual(breakdown.modality, 100.0)
        self.assertEqual(breakdown.compensation, 50.0)
        self.assertEqual(breakdown.recency, 50.0)
        expected = round(
            0.40 * breakdown.technical
            + 0.20 * breakdown.seniority
            + 0.20 * breakdown.modality
            + 0.10 * breakdown.compensation
            + 0.10 * breakdown.recency
        )
        self.assertEqual(breakdown.score, expected)
        self.assertEqual(breakdown.score, 90)

    def test_ineligible_job_scores_zero(self):
        profile = _profile()
        job = _job(location="Remote - Poland", requirements=["Python", "SQL"])

        breakdown = KeywordMatcher(profile).evaluate(job)

        self.assertFalse(breakdown.eligible)
        self.assertEqual(breakdown.score, 0)
        self.assertTrue(breakdown.reason.startswith("No elegible"))

    def test_breakdown_is_persisted_on_job(self):
        profile = _profile()
        job = _job()

        breakdown = KeywordMatcher(profile).evaluate(job)

        self.assertEqual(job.match_score, breakdown.score)
        self.assertEqual(job.match_reason, breakdown.reason)
        self.assertEqual(job.eligible, breakdown.eligible)
        self.assertEqual(job.eligibility_reason, breakdown.eligibility_reason)
        self.assertEqual(
            job.score_breakdown["skills_gap"],
            breakdown.skills_gap,
        )
        for key in (
            "technical",
            "seniority",
            "modality",
            "compensation",
            "recency",
            "eligible",
            "eligibility_reason",
            "work_mode",
            "remote_scope",
            "skills_found",
            "skills_gap",
            "evidence",
            "required_years",
            "experience_cap",
        ):
            self.assertIn(key, job.score_breakdown)

    def test_same_input_produces_same_score(self):
        profile = _profile()
        job = _job(
            requirements=["Python", "SQL", "Docker"],
            salary_range="USD 3000 - 4000 / month",
            posted_date="2026-11-30",
        )

        first = KeywordMatcher(profile).evaluate(job)
        second = KeywordMatcher(profile).evaluate(job)

        self.assertEqual(first.score, second.score)
        self.assertEqual(first.as_dict(), second.as_dict())

    def test_seniority_penalizes_explicit_experience_gap(self):
        profile = _profile(experience_years=1.5)
        job = _job(
            title="Senior Backend Engineer",
            requirements=["Python", "SQL", "5+ years of experience"],
        )

        breakdown = KeywordMatcher(profile).evaluate(job)

        self.assertEqual(breakdown.required_years, 5)
        self.assertEqual(breakdown.seniority, 80.0)
        self.assertEqual(breakdown.experience_cap, 45.0)
        self.assertEqual(
            apply_experience_cap(
                breakdown.score,
                breakdown.required_years,
                profile.experience_years,
            ),
            45.0,
        )

    def test_score_is_capped_when_required_experience_is_three_times(self):
        profile = _profile(experience_years=1.5)
        job = _job(
            title="Senior Backend Engineer",
            requirements=["Python", "SQL", "5+ years of experience"],
        )

        breakdown = KeywordMatcher(profile).evaluate(job)

        self.assertEqual(breakdown.experience_cap, 45.0)
        self.assertEqual(
            apply_experience_cap(
                breakdown.score,
                breakdown.required_years,
                profile.experience_years,
            ),
            45.0,
        )
        self.assertIn("Tope 45 (5/1.5x exp)", breakdown.reason)

    def test_score_is_capped_when_required_experience_is_two_times(self):
        profile = _profile(experience_years=1.5)
        job = _job(
            title="Senior Backend Engineer",
            requirements=["Python", "SQL", "3+ years of experience"],
        )

        breakdown = KeywordMatcher(profile).evaluate(job)

        self.assertEqual(breakdown.required_years, 3)
        self.assertEqual(breakdown.experience_cap, 55.0)
        self.assertEqual(
            apply_experience_cap(
                breakdown.score,
                breakdown.required_years,
                profile.experience_years,
            ),
            55.0,
        )

    def test_old_candidate_score_is_not_used_for_selection(self):
        job = Job(
            title="Backend Engineer",
            company="Acme",
            location="Remote",
            url="https://example.com/job",
            match_score=10,
            candidate_score=60,
        )

        selected = _select_llm_candidates(
            [job], min_score=25, max_jobs=10, max_per_company=3
        )

        self.assertEqual(selected, [])


if __name__ == "__main__":
    unittest.main()
