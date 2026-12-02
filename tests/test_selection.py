import unittest

from job_harbor.main import _select_llm_candidates
from job_harbor.model import Job


def _job(title, company, url, score, *, eligible=True):
    return Job(
        title=title,
        company=company,
        location="Remote",
        url=url,
        match_score=score,
        eligible=eligible,
    )


class CandidateSelectionTest(unittest.TestCase):
    def test_filters_by_score_and_company_cap_outside_top(self):
        jobs = [
            _job("A1", "A", "u1", 90),
            _job("A2", "A", "u2", 80),
            _job("A3", "A", "u3", 70),
            _job("B1", "B", "u4", 60),
            _job("C1", "C", "u5", 10),
        ]

        selected = _select_llm_candidates(
            jobs,
            min_score=30,
            max_jobs=10,
            max_per_company=2,
            top_guaranteed=2,
        )

        self.assertEqual([job.url for job in selected], ["u1", "u2", "u4"])

    def test_top_guaranteed_ignores_company_cap(self):
        jobs = [
            _job("A1", "A", "u1", 90),
            _job("A2", "A", "u2", 80),
            _job("A3", "A", "u3", 70),
        ]

        selected = _select_llm_candidates(
            jobs,
            min_score=0,
            max_jobs=10,
            max_per_company=1,
            top_guaranteed=3,
        )

        self.assertEqual([job.url for job in selected], ["u1", "u2", "u3"])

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

    def test_ineligible_jobs_are_skipped(self):
        jobs = [_job("A1", "A", "u1", 99, eligible=False)]

        selected = _select_llm_candidates(
            jobs, min_score=0, max_jobs=10, max_per_company=3
        )

        self.assertEqual(selected, [])

    def test_watchlist_reserves_slots_outside_top(self):
        jobs = [_job(f"J{i}", f"C{i}", f"u{i}", 90 - i) for i in range(10)]
        jobs.append(_job("Watched", "Acme", "watched", 40))

        selected = _select_llm_candidates(
            jobs,
            min_score=0,
            max_jobs=5,
            max_per_company=3,
            watchlist={"acme"},
            watchlist_slots=2,
            top_guaranteed=2,
        )

        self.assertIn("watched", [job.url for job in selected])
        self.assertEqual(len(selected), 5)

    def test_watchlist_does_not_exceed_budget(self):
        jobs = [
            _job("A1", "Acme", "a1", 50),
            _job("A2", "Acme", "a2", 40),
            _job("B1", "B", "b1", 90),
        ]

        selected = _select_llm_candidates(
            jobs,
            min_score=0,
            max_jobs=2,
            watchlist={"acme"},
            watchlist_slots=5,
            top_guaranteed=0,
        )

        self.assertEqual(len(selected), 2)

    def test_watchlist_respects_company_cap(self):
        jobs = [
            _job(f"A{i}", "Acme", f"a{i}", 50 - i) for i in range(5)
        ]

        selected = _select_llm_candidates(
            jobs,
            min_score=0,
            max_jobs=5,
            max_per_company=2,
            watchlist={"acme"},
            watchlist_slots=5,
            top_guaranteed=1,
        )

        self.assertEqual(len(selected), 2)

    def test_no_watchlist_keeps_order(self):
        jobs = [_job(f"J{i}", f"C{i}", f"u{i}", 90 - i) for i in range(5)]

        selected = _select_llm_candidates(
            jobs, min_score=0, max_jobs=3, watchlist=set()
        )

        self.assertEqual([job.url for job in selected], ["u0", "u1", "u2"])

    def test_ties_are_deterministic(self):
        jobs = [
            _job("B", "Beta", "b", 50),
            _job("A", "Acme", "a", 50),
        ]

        selected = _select_llm_candidates(
            jobs, min_score=0, max_jobs=2, top_guaranteed=2
        )

        self.assertEqual([job.url for job in selected], ["a", "b"])

    def test_default_band_keeps_top_fifteen_then_fills_to_forty(self):
        jobs = [_job(f"J{i}", f"C{i}", f"u{i}", 100 - i) for i in range(60)]

        selected = _select_llm_candidates(
            jobs, min_score=0, max_jobs=40, top_guaranteed=15
        )

        self.assertEqual(len(selected), 40)
        self.assertEqual([job.url for job in selected[:15]], [
            f"u{i}" for i in range(15)
        ])


if __name__ == "__main__":
    unittest.main()
