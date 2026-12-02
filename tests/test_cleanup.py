import os
import sqlite3
import tempfile
import unittest
from unittest import mock

from job_harbor import db
from job_harbor.cleanup import dedupe_database
from job_harbor.model import Job


class CleanupTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "jobs.db")
        self.patcher = mock.patch("job_harbor.db.DB_PATH", self.db_path)
        self.patcher.start()
        db.init_db()

    def tearDown(self):
        self.patcher.stop()
        self.temp_dir.cleanup()

    def _seed(
        self,
        run_id,
        url,
        *,
        title="Backend Engineer",
        company="Acme",
        description="short",
        source="linkedin",
        score=60,
    ):
        job = Job(
            title=title,
            company=company,
            location="Remote",
            url=url,
            description=description,
            source=source,
            match_score=score,
            eligible=True,
        )
        db.save_job(job, run_id=run_id, profile_sha="profile")
        db.update_job_score(
            job.url,
            score,
            "keyword",
            eligible=True,
            score_breakdown={"keyword_score": score},
            run_id=run_id,
            clear_llm=True,
        )

    def _count(self):
        conn = sqlite3.connect(self.db_path)
        try:
            return conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        finally:
            conn.close()

    def test_dry_run_reports_without_writing(self):
        first = db.start_run()
        second = db.start_run()
        self._seed(
            first,
            "https://example.com/job?utm_source=newsletter",
            description="short",
        )
        self._seed(
            second,
            "https://example.com/job?refId=abc",
            description="a much longer description",
            source="ats",
        )

        report = dedupe_database(apply=False)

        self.assertEqual(report["mode"], "dry-run")
        self.assertEqual(report["rows_before"], 2)
        self.assertEqual(report["rows_after"], 1)
        self.assertEqual(report["groups"], 1)
        self.assertEqual(report["merged"], 1)
        self.assertIsNone(report["backup"])
        self.assertEqual(self._count(), 2)

    def test_apply_merges_into_survivor_and_writes_backup(self):
        first = db.start_run()
        second = db.start_run()
        self._seed(
            first,
            "https://example.com/job?utm_source=newsletter",
            description="short",
            source="linkedin",
        )
        self._seed(
            second,
            "https://example.com/job?refId=abc",
            description="a much longer description",
            source="ats",
            score=80,
        )

        report = dedupe_database(apply=True)

        self.assertEqual(report["mode"], "apply")
        self.assertEqual(report["rows_before"], 2)
        self.assertEqual(report["rows_after"], 1)
        self.assertEqual(report["groups"], 1)
        self.assertEqual(self._count(), 1)
        self.assertTrue(report["backup"])
        self.assertTrue(os.path.exists(report["backup"]))

        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            row = dict(conn.execute("SELECT * FROM jobs").fetchone())
        finally:
            conn.close()

        self.assertEqual(row["url"], "https://example.com/job")
        self.assertEqual(row["description"], "a much longer description")
        self.assertEqual(row["source"], "ats+linkedin")
        self.assertEqual(row["first_seen_run"], first)
        self.assertEqual(row["last_seen_run"], second)

    def test_second_apply_is_idempotent(self):
        first = db.start_run()
        second = db.start_run()
        self._seed(first, "https://example.com/job?utm_source=a")
        self._seed(second, "https://example.com/job?utm_source=b")

        dedupe_database(apply=True)
        report = dedupe_database(apply=True)

        self.assertEqual(report["groups"], 0)
        self.assertEqual(report["merged"], 0)
        self.assertIsNone(report["backup"])
        self.assertEqual(self._count(), 1)

    def test_groups_same_job_key_with_different_urls(self):
        first = db.start_run()
        second = db.start_run()
        self._seed(first, "https://a.example/1", description="short")
        self._seed(
            second,
            "https://b.example/2",
            description="a much longer description",
        )

        report = dedupe_database(apply=True)

        self.assertEqual(report["groups"], 1)
        self.assertEqual(self._count(), 1)

    def test_no_duplicates_is_a_noop(self):
        run = db.start_run()
        self._seed(run, "https://example.com/one", title="One")
        self._seed(run, "https://example.com/two", title="Two")

        report = dedupe_database(apply=True)

        self.assertEqual(report["groups"], 0)
        self.assertEqual(report["rows_before"], 2)
        self.assertEqual(report["rows_after"], 2)
        self.assertEqual(self._count(), 2)


if __name__ == "__main__":
    unittest.main()
