import unittest

from job_harbor.main import _select_llm_candidates
from job_harbor.model import Job


def _job(title, company, url, score):
    return Job(
        title=title,
        company=company,
        location="Remote",
        url=url,
        match_score=score,
    )


class CandidateSelectionTest(unittest.TestCase):
    def test_filters_by_score_and_company_cap(self):
        jobs = [
            _job("A1", "A", "u1", 90),
            _job("A2", "A", "u2", 80),
            _job("A3", "A", "u3", 70),
            _job("B1", "B", "u4", 60),
            _job("C1", "C", "u5", 10),
        ]

        selected = _select_llm_candidates(
            jobs, min_score=30, max_jobs=10, max_per_company=2
        )

        self.assertEqual([job.url for job in selected], ["u1", "u2", "u4"])

    def test_respects_max_jobs(self):
        jobs = [_job(f"J{i}", f"C{i}", f"u{i}", 90 - i) for i in range(10)]

        selected = _select_llm_candidates(
            jobs, min_score=0, max_jobs=3, max_per_company=3
        )

        self.assertEqual(len(selected), 3)

    def test_dedupes_urls(self):
        jobs = [
            _job("A1", "A", "same", 90),
            _job("A1 duplicate", "A", "same", 80),
        ]

        selected = _select_llm_candidates(
            jobs, min_score=0, max_jobs=10, max_per_company=3
        )

        self.assertEqual(len(selected), 1)

    def test_zero_budget_returns_empty(self):
        jobs = [_job("A1", "A", "u1", 90)]
        self.assertEqual(
            _select_llm_candidates(jobs, min_score=0, max_jobs=0), []
        )


if __name__ == "__main__":
    unittest.main()
