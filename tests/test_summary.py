import os
import sqlite3
import tempfile
import unittest
from unittest import mock

from job_harbor import db
from job_harbor.model import Job
from job_harbor.summary import build_summary


def _job(title, company, url, score, *, eligible=True, source="linkedin"):
    return Job(
        title=title,
        company=company,
        location="Remote",
        remote=True,
        url=url,
        description="DESCRIPCION_PRIVADA_NO_DEBE_APARECER",
        source=source,
        match_score=score,
        match_reason="Skills: Python | Remoto Mundial",
        eligible=eligible,
        eligibility_reason="Remoto Mundial",
        score_breakdown={"eligibility_reason": "Remoto Mundial"},
    )


class SummaryTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "jobs.db")
        self.patcher = mock.patch("job_harbor.db.DB_PATH", self.db_path)
        self.patcher.start()
        db.init_db()

    def tearDown(self):
        self.patcher.stop()
        self.temp_dir.cleanup()

    def _save(self, job, run_id, profile_sha="profile-sha", llm_run_id=None):
        db.save_job(job, run_id=run_id, profile_sha=profile_sha)
        db.update_job_score(
            job.url,
            job.match_score,
            job.match_reason,
            eligible=job.eligible,
            eligibility_reason=job.eligibility_reason,
            score_breakdown=job.score_breakdown,
            llm_model="fake-model" if job.match_score > 70 else None,
            run_id=run_id,
            llm_run_id=llm_run_id,
        )

    def test_run_metadata_and_top_jobs(self):
        run_id = db.start_run(
            profile_sha="a" * 64, engine_sha="b" * 40, llm_model="gemini"
        )
        self._save(
            _job("Python Engineer", "Acme", "https://a/1", 88),
            run_id,
            llm_run_id=run_id,
        )
        self._save(
            _job("QA Automation", "Beta", "https://b/2", 60, source="ats"),
            run_id,
        )
        db.finish_run(
            run_id,
            total_jobs=2,
            matched_jobs=2,
            llm_used=True,
            eligible_jobs=2,
            llm_calls=3,
            llm_failures=1,
            llm_cached=2,
            llm_skipped=0,
            llm_selected=2,
            llm_evaluated_jobs=1,
            llm_failed_jobs=1,
            llm_model="fake-model",
            sources=[
                {"name": "linkedin", "count": 1},
                {"name": "ats", "count": 1, "errors": ["acme: timeout"]},
            ],
        )

        summary = build_summary()

        self.assertIn("## Job Harbor Results", summary)
        self.assertIn("Ejecución:** #1", summary)
        self.assertIn("`aaaaaaaa`", summary)
        self.assertIn("`bbbbbbbb`", summary)
        self.assertIn("llamadas 3", summary)
        self.assertIn("seleccionadas 2", summary)
        self.assertIn("evaluadas 1", summary)
        self.assertIn("cacheadas 2", summary)
        self.assertIn("fallidas 1", summary)
        self.assertIn("errores 1", summary)
        self.assertIn("Cobertura top 2:** 1/2", summary)
        self.assertIn("LLM viejo en el top:** 0", summary)
        self.assertIn("fake-model", summary)
        self.assertIn("| 88 |", summary)
        self.assertIn("Python Engineer", summary)
        self.assertIn("`linkedin`: 1 ofertas", summary)
        self.assertIn("acme: timeout", summary)
        self.assertNotIn("DESCRIPCION_PRIVADA", summary)

    def test_ineligible_jobs_are_excluded(self):
        run_id = db.start_run(profile_sha="p" * 64)
        self._save(
            _job(
                "Visa only",
                "Otra",
                "https://x/1",
                99,
                eligible=False,
            ),
            run_id,
        )
        self._save(_job("Valid", "Acme", "https://x/2", 40), run_id)
        db.finish_run(
            run_id,
            total_jobs=2,
            matched_jobs=1,
            eligible_jobs=1,
            sources=[],
        )

        summary = build_summary()

        self.assertNotIn("Visa only", summary)
        self.assertIn("Valid", summary)
        self.assertIn("| Elegibles | 1 |", summary)
        self.assertIn("| Relevantes (≥30) | 1 |", summary)

    def test_summary_without_run_uses_database_totals(self):
        self._save(_job("Stored Job", "Acme", "https://x/1", 55), None)

        summary = build_summary()

        self.assertIn("sin fila en `runs`", summary)
        self.assertIn("| Ofertas de la corrida | 1 |", summary)
        self.assertIn("Stored Job", summary)

    def test_limit_and_min_score(self):
        run_id = db.start_run()
        for index, score in enumerate([90, 80, 70, 20]):
            self._save(
                _job(f"Job {index}", "Acme", f"https://x/{index}", score),
                run_id,
            )
        db.finish_run(
            run_id, total_jobs=4, matched_jobs=3, eligible_jobs=4, sources=[]
        )

        summary = build_summary(min_score=50, limit=1)

        self.assertIn("Job 0", summary)
        self.assertNotIn("Job 1", summary)
        self.assertIn("Relevantes (≥50)", summary)

    def test_summary_excludes_jobs_from_previous_run(self):
        first = db.start_run()
        self._save(_job("Old high", "Acme", "https://x/old", 95), first)
        db.finish_run(
            first, total_jobs=1, matched_jobs=1, eligible_jobs=1, sources=[]
        )
        second = db.start_run()
        self._save(_job("New low", "Beta", "https://x/new", 40), second)
        db.finish_run(
            second, total_jobs=1, matched_jobs=1, eligible_jobs=1, sources=[]
        )

        summary = build_summary()

        self.assertNotIn("Old high", summary)
        self.assertIn("New low", summary)

        first_summary = build_summary(run_id=first)
        self.assertIn("Old high", first_summary)
        self.assertNotIn("New low", first_summary)

    def test_keyword_update_clears_stale_llm_metadata(self):
        first = db.start_run()
        job = _job("Reevaluated", "Acme", "https://x/reeval", 80)
        db.save_job(job, run_id=first, profile_sha="profile-sha")
        db.update_job_score(
            job.url,
            80,
            "keyword",
            llm_score=70,
            llm_model="fake-model",
            run_id=first,
            llm_run_id=first,
        )
        second = db.start_run()
        db.update_job_score(
            job.url,
            75,
            "keyword again",
            run_id=second,
            clear_llm=True,
        )

        row = db.get_job(job.url)

        self.assertEqual(row["last_seen_run"], second)
        self.assertIsNone(row["llm_score"])
        self.assertIsNone(row["llm_model"])
        self.assertIsNone(row["llm_run_id"])

    def test_summary_flags_stale_llm_in_current_run(self):
        old = db.start_run()
        current = db.start_run()
        job = _job("Stale", "Acme", "https://x/stale", 80)
        self._save(job, current, llm_run_id=old)
        db.finish_run(
            current,
            total_jobs=1,
            matched_jobs=1,
            eligible_jobs=1,
            sources=[],
        )

        summary = build_summary()

        self.assertIn("Cobertura top 1:** 0/1", summary)
        self.assertIn("LLM viejo en el top:** 1", summary)

    def test_summary_shows_truncated_llm_errors(self):
        run = db.start_run()
        db.finish_run(
            run,
            total_jobs=0,
            matched_jobs=0,
            eligible_jobs=0,
            llm_used=True,
            llm_errors=["gemini:model: timeout " + "x" * 300],
            sources=[],
        )

        summary = build_summary()

        self.assertIn("### Errores LLM", summary)
        self.assertIn("timeout", summary)
        self.assertNotIn("x" * 200, summary)


class MigrationTest(unittest.TestCase):
    def test_init_db_upgrades_legacy_tables_idempotently(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        db_path = os.path.join(temp_dir.name, "jobs.db")

        connection = sqlite3.connect(db_path)
        connection.execute(
            """
            CREATE TABLE jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                company TEXT NOT NULL,
                location TEXT,
                remote INTEGER DEFAULT 0,
                url TEXT UNIQUE NOT NULL,
                description TEXT,
                requirements TEXT,
                source TEXT,
                salary_range TEXT,
                posted_date TEXT,
                match_score REAL DEFAULT 0.0,
                match_reason TEXT,
                created_at TEXT DEFAULT (datetime('now')),
                updated_at TEXT DEFAULT (datetime('now'))
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT DEFAULT (datetime('now')),
                total_jobs INTEGER DEFAULT 0,
                matched_jobs INTEGER DEFAULT 0,
                llm_used INTEGER DEFAULT 0
            )
            """
        )
        connection.commit()
        connection.close()

        with mock.patch("job_harbor.db.DB_PATH", db_path):
            db.init_db()
            db.init_db()
            conn = db.get_connection()
            try:
                job_columns = {
                    row[1] for row in conn.execute("PRAGMA table_info(jobs)")
                }
                run_columns = {
                    row[1] for row in conn.execute("PRAGMA table_info(runs)")
                }
            finally:
                conn.close()

        self.assertTrue(
            {
                "llm_model",
                "profile_sha",
                "first_seen_run",
                "last_seen_run",
                "llm_run_id",
                "score_breakdown",
                "llm_score",
            }.issubset(job_columns)
        )
        self.assertTrue(
            {
                "profile_sha",
                "engine_sha",
                "llm_model",
                "llm_calls",
                "llm_failures",
                "llm_cached",
                "llm_skipped",
                "llm_selected",
                "llm_evaluated_jobs",
                "llm_failed_jobs",
                "llm_duration_ms",
                "llm_errors_json",
                "llm_mixed",
                "sources_json",
                "eligible_jobs",
                "started_at",
                "finished_at",
            }.issubset(run_columns)
        )


if __name__ == "__main__":
    unittest.main()
