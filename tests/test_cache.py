import os
import tempfile
import unittest
from unittest import mock

from job_harbor import db


class LLMCacheTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "jobs.db")
        self.patcher = mock.patch("job_harbor.db.DB_PATH", self.db_path)
        self.patcher.start()
        db.init_db()

    def tearDown(self):
        self.patcher.stop()
        self.temp_dir.cleanup()

    def test_save_and_get(self):
        db.save_llm_evaluation(
            cache_key="key-1",
            description_hash="desc",
            profile_hash="profile",
            model="model-a",
            rubric_version="v1",
            score=82,
            reason="✨ IA: buen encaje",
            skills_match=["Python", "SQL"],
            skills_gap=["Java"],
        )

        row = db.get_llm_evaluation("key-1")

        self.assertIsNotNone(row)
        self.assertEqual(row["score"], 82)
        self.assertEqual(row["reason"], "✨ IA: buen encaje")
        self.assertEqual(row["skills_match"], ["Python", "SQL"])
        self.assertEqual(row["skills_gap"], ["Java"])
        self.assertEqual(row["model"], "model-a")

    def test_missing_returns_none(self):
        self.assertIsNone(db.get_llm_evaluation("missing"))

    def test_upsert_refreshes_score(self):
        db.save_llm_evaluation(
            "key-1", "desc", "profile", "model-a", "v1", 50
        )
        db.save_llm_evaluation(
            "key-1", "desc", "profile", "model-b", "v1", 70
        )

        row = db.get_llm_evaluation("key-1")

        self.assertEqual(row["score"], 70)
        self.assertEqual(row["model"], "model-b")

    def test_expired_entry_is_ignored(self):
        db.save_llm_evaluation(
            "key-1", "desc", "profile", "model-a", "v1", 50, ttl_days=0
        )

        row = db.get_llm_evaluation(
            "key-1", now="2999-01-01T00:00:00"
        )

        self.assertIsNone(row)


if __name__ == "__main__":
    unittest.main()
