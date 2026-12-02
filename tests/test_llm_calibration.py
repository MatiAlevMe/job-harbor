import json
import os
import tempfile
import unittest
from unittest import mock

from job_harbor import db
from job_harbor.main import _apply_llm_result
from job_harbor.model import Job


class ApplyLLMResultTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "jobs.db")
        self.patcher = mock.patch("job_harbor.db.DB_PATH", self.db_path)
        self.patcher.start()
        db.init_db()

    def tearDown(self):
        self.patcher.stop()
        self.temp_dir.cleanup()

    def _job(self, score=81, url="https://example.com/job", required_years=0):
        return Job(
            title="Backend Engineer",
            company="Acme",
            location="Remote",
            remote=True,
            url=url,
            match_score=score,
            match_reason="keyword",
            eligible=True,
            score_breakdown={
                "keyword_score": score,
                "required_years": required_years,
            },
        )

    def _seed(self, job, run_id):
        db.save_job(job, run_id=run_id, profile_sha="profile-sha")
        db.update_job_score(
            job.url,
            job.match_score,
            job.match_reason,
            eligible=job.eligible,
            score_breakdown=job.score_breakdown,
            run_id=run_id,
            clear_llm=True,
        )

    def test_clear_mismatch_is_capped_and_run_scoped(self):
        run_id = db.start_run()
        job = self._job(score=81)
        self._seed(job, run_id)

        final = _apply_llm_result(job, 10, "IA mismatch", run_id=run_id)

        row = db.get_job(job.url)
        breakdown = json.loads(row["score_breakdown"])
        self.assertEqual(final, 40)
        self.assertEqual(row["match_score"], 40)
        self.assertEqual(row["llm_score"], 10)
        self.assertEqual(row["llm_run_id"], run_id)
        self.assertEqual(breakdown["keyword_score"], 81)
        self.assertEqual(breakdown["final_score"], 40)
        self.assertTrue(breakdown["llm_veto"])
        self.assertEqual(breakdown["llm_bonus"], 0)
        self.assertEqual(breakdown["llm_adjustment"], -41)

    def test_strong_fit_gets_a_bounded_bonus(self):
        run_id = db.start_run()
        job = self._job(score=82)
        self._seed(job, run_id)

        final = _apply_llm_result(job, 85, "IA strong fit", run_id=run_id)

        self.assertEqual(final, 84.5)
        self.assertEqual(job.match_score, 84.5)
        self.assertEqual(job.score_breakdown["llm_bonus"], 2.5)
        self.assertFalse(job.score_breakdown["llm_veto"])

    def test_middle_band_is_unchanged(self):
        run_id = db.start_run()
        job = self._job(score=70)
        self._seed(job, run_id)

        final = _apply_llm_result(job, 45, "IA neutral", run_id=run_id)

        self.assertEqual(final, 70)
        self.assertFalse(job.score_breakdown["llm_veto"])
        self.assertEqual(job.score_breakdown["llm_bonus"], 0)
        self.assertEqual(job.score_breakdown["llm_adjustment"], 0)

    def test_experience_cap_is_applied_once_after_bonus(self):
        run_id = db.start_run()
        job = self._job(score=80, required_years=6)
        self._seed(job, run_id)

        final = _apply_llm_result(
            job,
            90,
            "IA strong fit",
            run_id=run_id,
            experience_years=1.5,
        )

        self.assertEqual(final, 45)
        self.assertEqual(job.score_breakdown["experience_cap"], 45)
        self.assertEqual(job.score_breakdown["final_score"], 45)

    def test_veto_precedes_experience_cap(self):
        run_id = db.start_run()
        job = self._job(score=80, required_years=6)
        self._seed(job, run_id)

        final = _apply_llm_result(
            job,
            20,
            "IA mismatch",
            run_id=run_id,
            experience_years=1.5,
        )

        self.assertEqual(final, 40)
        self.assertTrue(job.score_breakdown["llm_veto"])
        self.assertEqual(job.score_breakdown["experience_cap"], 45)


if __name__ == "__main__":
    unittest.main()
